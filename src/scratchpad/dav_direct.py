"""WebDAV 远程文件直编一期的纯逻辑与缓存登记（1.18.44，不依赖 GTK）。

设计要点：
- 复用既有 WebDavClient / WebDavConfig（含 dav_secret 加密口令）与「关联本机文件」
  模型：远程文件先下载到应用内缓存，文档 source_path 指向缓存；
- 只有显式 Ctrl+S 才上传（自动保存仅写内部库 + 本地缓存），避免网络风暴；
- 上传带 If-Match（打开/上次成功上传时的 ETag），412 映射为
  WebDavConflictException，由 UI 提供「对比 / 覆盖 / 重载」处置；
- 登记信息（doc_id → 远端路径 + ETag + 缓存路径）持久化在 meta `dav_direct`，
  不含凭据；凭据始终取自已配置的云同步设置。
"""

from __future__ import annotations

import hashlib
import json
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from . import paths
from .dav_client import WebDavClient, WebDavConfig, WebDavConflictException


@dataclass
class RemoteBinding:
    doc_id: str
    remote_path: str
    cache_path: str
    etag: str | None = None
    last_modified: int | None = None
    scheme: str = "webdav"  # "webdav" | "sftp"
    link_id: str = ""       # 1.18.47：关联远程连接列表条目，确保 Ctrl+S 走原连接

    def to_dict(self) -> dict:
        return {
            "doc_id": self.doc_id,
            "remote_path": self.remote_path,
            "cache_path": self.cache_path,
            "etag": self.etag,
            "last_modified": self.last_modified,
            "scheme": self.scheme,
            "link_id": self.link_id,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "RemoteBinding":
        return cls(
            doc_id=str(data["doc_id"]),
            remote_path=str(data.get("remote_path", "")),
            cache_path=str(data.get("cache_path", "")),
            etag=data.get("etag"),
            last_modified=data.get("last_modified"),
            scheme=str(data.get("scheme", "webdav")),
            link_id=str(data.get("link_id", "")),
        )


def cache_path_for(cfg, remote_path: str, *, scheme: str = "webdav") -> Path:
    """按协议 + 服务器 + root + 远端路径哈希隔离缓存文件名，保留扩展名以利高亮。"""
    if isinstance(cfg, WebDavConfig):
        identity = f"{cfg.server_url}|{cfg.root}"
    else:
        identity = f"{getattr(cfg, 'host', '')}:{getattr(cfg, 'port', 22)}|{getattr(cfg, 'root', '')}"
    key = f"{scheme}|{identity}|{remote_path}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    name = Path(remote_path).name or "remote.txt"
    return paths.data_root() / "remote_cache" / digest / name


class WebDavGateway:
    """统一远程网关接口的 WebDAV 实现（与 SftpGateway 对称）。"""

    scheme = "webdav"

    def __init__(self, cfg: WebDavConfig) -> None:
        self.cfg = cfg
        self.client = WebDavClient()

    def list(self, path: str = "", *, include_dirs: bool = False):
        return self.client.list(self.cfg, path, include_dirs=include_dirs)

    def stat(self, path: str = ""):
        return self.client.stat(self.cfg, path)

    def get(self, path: str) -> bytes:
        return self.client.get(self.cfg, path)

    def put(self, path: str, data: bytes, if_match: str | None = None):
        return self.client.put(self.cfg, path, data, if_match=if_match)


def parse_dav_url(raw: str) -> WebDavConfig | None:
    """解析完整 WebDAV / HTTP(S) 链接（dav:// / davs:// / http:// / https://）为分项配置。

    形如 ``dav://admin:123456@10.42.239.39:5244/dav/backups/backups/zibsolk``：
    - scheme dav→http、davs→https；
    - 账号密码取自 userinfo（URL 解码，允许无凭据的公开链接）；
    - 路径首段作为服务器地址末段（如 /dav，AList 入口），其余作为远端根路径。

    非 http(s)/dav(s) 链接（如 sftp://、ftp://）或无主机名返回 None。
    """
    text = (raw or "").strip()
    if "://" not in text:
        return None
    try:
        u = urllib.parse.urlparse(text)
    except ValueError:
        return None
    scheme = {"dav": "http", "davs": "https"}.get(u.scheme.lower(), u.scheme.lower())
    if scheme not in ("http", "https") or not u.hostname:
        return None
    host = u.hostname
    netloc = host
    if ":" in (u.netloc.rsplit("@", 1)[-1]):
        port = u.netloc.rsplit("@", 1)[-1].rsplit(":", 1)[1]
        netloc = f"{host}:{port}"
    server_url = f"{scheme}://{netloc}"
    segments = [s for s in (u.path or "").split("/") if s]
    root = ""
    if segments:
        server_url += "/" + urllib.parse.unquote(segments[0])
        root = "/".join(urllib.parse.unquote(s) for s in segments[1:])
    username = urllib.parse.unquote(u.username or "") if u.username else ""
    password = urllib.parse.unquote(u.password or "") if u.password else ""
    return WebDavConfig(server_url, root, username, password)


def decode_bytes(raw: bytes) -> str:
    """按 UTF-8(BOM) / GB18030 / UTF-16 依次尝试解码，失败按替换解码。"""
    for enc in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def download_remote(
    gateway, remote_path: str, cache_path: Path, *, scheme: str = "webdav"
) -> RemoteBinding:
    """下载远端文件到缓存并返回版本标识（ETag / mtime:size）；写缓存用原子写。"""
    from .store import _atomic_write

    data = gateway.get(remote_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(cache_path, data, mode=0o644)
    entry = gateway.stat(remote_path)
    return RemoteBinding(
        doc_id="",
        remote_path=remote_path,
        cache_path=str(cache_path),
        etag=entry.etag if entry else None,
        last_modified=getattr(entry, "last_modified", None),
        scheme=scheme,
    )


def upload_remote(gateway, remote_path: str, data: bytes, etag: str | None) -> str | None:
    """带版本比对上传，返回新版本；远端已变更抛冲突异常。"""
    new_etag = gateway.put(remote_path, data, if_match=etag)
    if new_etag is None:
        entry = gateway.stat(remote_path)
        new_etag = entry.etag if entry else None
    return new_etag


class RemoteRegistry:
    """doc_id → RemoteBinding 的持久化登记表。"""

    META_KEY = "dav_direct"

    def __init__(self, store) -> None:
        self._store = store
        self._bindings: dict[str, RemoteBinding] = {}
        self.load()

    def load(self) -> None:
        raw = self._store.get_meta(self.META_KEY, "") or ""
        try:
            data = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            data = {}
        if isinstance(data, dict):
            self._bindings = {
                k: RemoteBinding.from_dict(v) for k, v in data.items()
                if isinstance(v, dict) and v.get("doc_id") == k
            }

    def _flush(self) -> None:
        self._store.set_meta(
            self.META_KEY,
            json.dumps({k: v.to_dict() for k, v in self._bindings.items()},
                       ensure_ascii=False),
            wait=True,
        )

    def get(self, doc_id: str) -> RemoteBinding | None:
        return self._bindings.get(doc_id)

    def register(self, binding: RemoteBinding) -> None:
        self._bindings[binding.doc_id] = binding
        self._flush()

    def update_etag(self, doc_id: str, etag: str | None,
                    last_modified: int | None = None) -> None:
        b = self._bindings.get(doc_id)
        if b is None:
            return
        b.etag = etag
        if last_modified is not None:
            b.last_modified = last_modified
        self._flush()

    def unregister(self, doc_id: str) -> None:
        if doc_id in self._bindings:
            del self._bindings[doc_id]
            self._flush()

    def __len__(self) -> int:
        return len(self._bindings)


__all__ = [
    "RemoteBinding",
    "WebDavGateway",
    "RemoteRegistry",
    "WebDavConflictException",
    "cache_path_for",
    "decode_bytes",
    "download_remote",
    "parse_dav_url",
    "upload_remote",
]
