"""SFTP/SSH 远程文件直编的纯逻辑与网关（1.18.44，与 WebDAV 一期共用 UI）。

- 复用已安装的 paramiko（4.0.0 实测），不依赖 sshpass / GVfs；
- URL 解析：sftp://user:pass@host:port/path → 路径作为相对 home 的 root
  （如 sftp://cng:0000@10.42.239.35:22/Downloads → root=Downloads）；
- 乐观并发：SFTP 无 ETag，用 st_mtime + st_size 组合成版本串充当 If-Match，
  写前 stat 比对，变化则抛 SftpConflictException（复用 WebDAV 冲突三选一）。
"""

from __future__ import annotations

import json
import posixpath
import stat as stat_mod
import urllib.parse
from dataclasses import dataclass

class SftpConflictException(Exception):
    """远端已变更（mtime/size 与打开时不一致）。"""


@dataclass
class SftpProfile:
    host: str
    port: int = 22
    username: str = ""
    password: str = ""
    root: str = ""

    def to_dict(self) -> dict:
        return {
            "host": self.host,
            "port": self.port,
            "username": self.username,
            "password": self.password,
            "root": self.root,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SftpProfile":
        try:
            port = int(data.get("port", 22))
        except (TypeError, ValueError):
            port = 22
        return cls(
            host=str(data.get("host", "")),
            port=port,
            username=str(data.get("username", "")),
            password=str(data.get("password", "")),
            root=str(data.get("root", "")),
        )


def parse_sftp_url(raw: str) -> SftpProfile | None:
    """解析 sftp://user:pass@host:port/path；非 sftp 链接返回 None。"""
    text = (raw or "").strip()
    if not text.lower().startswith("sftp://"):
        return None
    try:
        u = urllib.parse.urlparse(text)
    except ValueError:
        return None
    if not u.hostname:
        return None
    try:
        port = u.port or 22
    except ValueError:
        port = 22
    root = "/".join(urllib.parse.unquote(s) for s in (u.path or "").split("/") if s)
    return SftpProfile(
        host=u.hostname,
        port=port,
        username=urllib.parse.unquote(u.username or "") if u.username else "",
        password=urllib.parse.unquote(u.password or "") if u.password else "",
        root=root,
    )


@dataclass
class SftpEntry:
    name: str
    is_dir: bool
    size: int | None = None
    etag: str | None = None


def version_of(attrs) -> str:
    """以 mtime + size 构造版本标识（与 WebDAV ETag 接口对齐）。"""
    return f"{getattr(attrs, 'st_mtime', 0)}:{getattr(attrs, 'st_size', 0)}"


def is_dir_attr(attrs) -> bool:
    mode = getattr(attrs, "st_mode", 0)
    return stat_mod.S_ISDIR(mode) if mode else False


class SftpGateway:
    """对单台 SFTP 服务器的连接与文件操作（懒连接，失败可重试）。"""

    def __init__(self, profile: SftpProfile) -> None:
        self.profile = profile
        self._transport = None
        self._sftp = None

    def _client(self):
        if self._sftp is None:
            import paramiko

            transport = paramiko.Transport((self.profile.host, self.profile.port))
            transport.connect(
                username=self.profile.username, password=self.profile.password
            )
            self._transport = transport
            self._sftp = paramiko.SFTPClient.from_transport(transport)
        return self._sftp

    def close(self) -> None:
        if self._sftp is not None:
            try:
                self._sftp.close()
            except Exception:  # noqa: BLE001
                pass
            self._sftp = None
        if self._transport is not None:
            try:
                self._transport.close()
            except Exception:  # noqa: BLE001
                pass
            self._transport = None

    def _full(self, path: str) -> str:
        root = self.profile.root.strip("/")
        rel = (path or "").strip("/")
        if root and rel:
            return f"{root}/{rel}"
        return root or rel or "."

    def stat(self, path: str = "") -> SftpEntry | None:
        client = self._client()
        try:
            attrs = client.stat(self._full(path))
        except FileNotFoundError:
            return None
        return SftpEntry(
            name=posixpath.basename(self._full(path)) or self.profile.host,
            is_dir=is_dir_attr(attrs),
            size=getattr(attrs, "st_size", None),
            etag=version_of(attrs),
        )

    def list(self, path: str = "", *, include_dirs: bool = False) -> list[SftpEntry]:
        client = self._client()
        out: list[SftpEntry] = []
        for attrs in client.listdir_attr(self._full(path)):
            directory = is_dir_attr(attrs)
            if directory and not include_dirs:
                continue
            out.append(SftpEntry(
                name=attrs.filename,
                is_dir=directory,
                size=getattr(attrs, "st_size", None),
                etag=version_of(attrs),
            ))
        return out

    def get(self, path: str) -> bytes:
        client = self._client()
        with client.open(self._full(path), "rb") as f:
            return f.read()

    def put(self, path: str, data: bytes, if_match: str | None = None) -> str | None:
        client = self._client()
        full = self._full(path)
        try:
            before = client.stat(full)
        except FileNotFoundError:
            before = None
        if if_match and (before is None or version_of(before) != if_match):
            raise SftpConflictException(f"远端已更新: {path}")
        with client.open(full, "wb") as f:
            f.write(data)
        after = client.stat(full)
        return version_of(after)


class SftpRegistry:
    """SFTP 连接配置持久化（密码由调用方经 dav_secret 加密后存入 meta）。"""

    META_KEY = "sftp_direct_profile"

    def __init__(self, store) -> None:
        self._store = store
        self.profile: SftpProfile | None = None
        self.load()

    def load(self) -> None:
        from . import dav_secret

        raw = self._store.get_meta(self.META_KEY, "") or ""
        try:
            data = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            data = {}
        if not isinstance(data, dict) or not data.get("host"):
            self.profile = None
            return
        p = SftpProfile.from_dict(data)
        p.password = dav_secret.decrypt(p.password)
        self.profile = p

    def save(self, profile: SftpProfile) -> None:
        from . import dav_secret

        self.profile = profile
        data = profile.to_dict()
        data["password"] = dav_secret.encrypt(profile.password)
        self._store.set_meta(self.META_KEY, json.dumps(data, ensure_ascii=False), wait=True)


__all__ = [
    "SftpConflictException",
    "SftpEntry",
    "SftpGateway",
    "SftpProfile",
    "SftpRegistry",
    "parse_sftp_url",
]
