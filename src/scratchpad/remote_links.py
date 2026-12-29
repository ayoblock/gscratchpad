"""远程连接列表：多条连接持久化、去重、单条/全部清除（1.18.47）。

- 独立于云同步的单槽位 `webdav` 配置，支持同一 IP / 主机下保存多条不同路径的连接；
- 去重键 = 协议 + 服务器/主机 + 端口 + 根路径 + 用户名，相同则更新凭据，不同则新增；
- 口令沿用 `dav_secret` AES-256-GCM 加密存储；
- 首次启用时从旧 `webdav` / `sftp_direct_profile` 单槽位迁移，避免老连接丢失。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from . import dav_secret, dav_direct, sftp_direct


@dataclass
class RemoteLink:
    id: str
    scheme: str  # "webdav" | "sftp"
    url: str
    server_url: str = ""
    root: str = ""
    host: str = ""
    port: int = 0
    username: str = ""
    password: str = ""

    @property
    def display(self) -> str:
        """脱敏展示文本（隐藏密码，仅保留协议、用户、主机与路径）。"""
        text = self.url or self._compose_url()
        return re.sub(r"(://[^:@/]+):[^@]*@", r"\1:***@", text)

    @staticmethod
    def strip_secret(url: str) -> str:
        """从链接中剔除 userinfo 密码，避免明文口令落盘。"""
        return re.sub(r"(://[^:@/]+):[^@]*@", r"\1@", (url or "").strip())

    def _compose_url(self) -> str:
        if self.scheme == "sftp":
            prefix = f"sftp://{self.username}@{self.host}:{self.port or 22}"
            return f"{prefix}/{self.root}" if self.root else prefix
        base = self.server_url.rstrip("/")
        return f"{base}/{self.root.strip('/')}" if self.root.strip("/") else base

    def gateway(self):
        """按连接构造统一网关（WebDavGateway / SftpGateway）。"""
        if self.scheme == "sftp":
            return sftp_direct.SftpGateway(
                sftp_direct.SftpProfile(
                    host=self.host,
                    port=self.port or 22,
                    username=self.username,
                    password=self.password,
                    root=self.root,
                )
            )
        return dav_direct.WebDavGateway(
            dav_direct.WebDavConfig(
                self.server_url, self.root, self.username, self.password
            )
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "scheme": self.scheme,
            "url": self.url,
            "server_url": self.server_url,
            "root": self.root,
            "host": self.host,
            "port": self.port,
            "username": self.username,
            "password": dav_secret.encrypt(self.password),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "RemoteLink | None":
        scheme = str(data.get("scheme", ""))
        if scheme not in ("webdav", "sftp"):
            return None
        return cls(
            id=str(data.get("id", "")),
            scheme=scheme,
            url=str(data.get("url", "")),
            server_url=str(data.get("server_url", "")),
            root=str(data.get("root", "")),
            host=str(data.get("host", "")),
            port=int(data.get("port", 22) if scheme == "sftp" else data.get("port", 0) or 0),
            username=str(data.get("username", "")),
            password=dav_secret.decrypt(data.get("password", "")),
        )


class RemoteLinkStore:
    META_KEY = "remote_links"

    def __init__(self, store) -> None:
        self._store = store
        self._links: list[RemoteLink] = []
        self.load()

    def load(self) -> None:
        raw = self._store.get_meta(self.META_KEY, "") or ""
        try:
            data = json.loads(raw) if raw else []
        except (TypeError, ValueError):
            data = []
        self._links = [
            link for item in data if isinstance(item, dict)
            if (link := RemoteLink.from_dict(item)) is not None and link.id
        ]
        if not self._links:
            self._migrate_legacy()

    def _migrate_legacy(self) -> None:
        """从旧单槽位配置迁移一次（不删除旧键，避免影响云同步）。"""
        raw_dav = self._store.get_meta("webdav", "") or ""
        if raw_dav:
            try:
                d = json.loads(raw_dav)
                if d.get("server_url"):
                    cfg = dav_direct.WebDavConfig(
                        d.get("server_url", ""),
                        d.get("root", ""),
                        d.get("username", ""),
                        dav_secret.decrypt(d.get("password", "")),
                    )
                    self.add(
                        "webdav", "",
                        server_url=cfg.server_url, root=cfg.root,
                        username=cfg.username, password=cfg.password,
                    )
            except (TypeError, ValueError):
                pass
        raw_sftp = self._store.get_meta("sftp_direct_profile", "") or ""
        if raw_sftp:
            try:
                p = sftp_direct.SftpProfile.from_dict(json.loads(raw_sftp))
                if p.host:
                    self.add(
                        "sftp", "",
                        host=p.host, port=p.port, root=p.root,
                        username=p.username, password=p.password,
                    )
            except (TypeError, ValueError):
                pass

    def _flush(self) -> None:
        self._store.set_meta(
            self.META_KEY,
            json.dumps([link.to_dict() for link in self._links], ensure_ascii=False),
            wait=True,
        )

    @staticmethod
    def key_of(link: RemoteLink) -> str:
        if link.scheme == "sftp":
            parts = ("sftp", link.host, link.port or 22,
                     link.root.strip("/"), link.username)
        else:
            parts = ("webdav", link.server_url.rstrip("/"),
                     link.root.strip("/"), link.username)
        return "|".join(str(p) for p in parts)

    def all(self) -> list[RemoteLink]:
        return list(self._links)

    def get(self, link_id: str) -> RemoteLink | None:
        return next((link for link in self._links if link.id == link_id), None)

    def add(self, scheme: str, raw_url: str = "", *, server_url: str = "",
            root: str = "", host: str = "", port: int = 0,
            username: str = "", password: str = "") -> RemoteLink:
        """新增或按去重键更新连接；同 IP 不同路径/凭据各自独立保留。"""
        link = RemoteLink(
            id="", scheme=scheme, url=RemoteLink.strip_secret(raw_url),
            server_url=server_url, root=root, host=host,
            port=port, username=username, password=password,
        )
        if not link.url:
            link.url = link._compose_url()
        key = self.key_of(link)
        link.id = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
        for i, existing in enumerate(self._links):
            if existing.id == link.id:
                self._links[i] = link
                self._flush()
                return link
        self._links.append(link)
        self._flush()
        return link

    def remove(self, link_id: str) -> None:
        before = len(self._links)
        self._links = [link for link in self._links if link.id != link_id]
        if len(self._links) != before:
            self._flush()

    def clear(self) -> None:
        if self._links:
            self._links.clear()
            self._flush()
