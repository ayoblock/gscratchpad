# -*- coding: utf-8 -*-
"""WebDAV 云同步配置与调度（对齐 /home/cng/WorkBuddy/zibsolk 同方案）。

与 zibsolk 一致：手动触发同步（设置对话框「保存并同步」/ 工具栏「立即同步」），
不做整库 zip 备份、不做自动定时同步。配置存 meta `webdav`（JSON），口令用
AES-256-GCM 加密（dav_secret），三态基线存 SQLite `sync_state` 表。
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from . import dav_secret
from .dav_client import WebDavClient, WebDavConfig
from .dav_sync import SyncEngine, SyncReport
from .store import Store

POLICIES = ("KEEP_BOTH", "REMOTE_WINS", "LOCAL_WINS")
POLICY_LABELS = ("保留双方", "远端优先", "本地优先")


class SyncManager:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.config: WebDavConfig | None = None
        self.local_dir: Path | None = None
        self.policy: str = "KEEP_BOTH"
        self.on_status = None
        self.load()

    def load(self) -> None:
        raw = self.store.get_meta("webdav", "")
        if not raw:
            return
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return
        url = data.get("server_url", "")
        if not url:
            return
        self.config = WebDavConfig(
            url,
            data.get("root", ""),
            data.get("username", ""),
            dav_secret.decrypt(data.get("password", "")),
        )
        self.local_dir = Path(data["sync_dir"]) if data.get("sync_dir") else None
        self.policy = data.get("policy", "KEEP_BOTH")
        if self.policy not in POLICIES:
            self.policy = "KEEP_BOTH"

    def save_config(
        self, cfg: WebDavConfig, local_dir: Path | None, policy: str
    ) -> None:
        self.config = cfg
        self.local_dir = Path(local_dir) if local_dir else None
        self.policy = policy if policy in POLICIES else "KEEP_BOTH"
        self.store.set_meta(
            "webdav",
            json.dumps(
                {
                    "server_url": cfg.server_url,
                    "root": cfg.root,
                    "username": cfg.username,
                    "password": dav_secret.encrypt(cfg.password),
                    "sync_dir": str(self.local_dir) if self.local_dir else None,
                    "policy": self.policy,
                    "scheme": dav_secret.SCHEME,
                },
                ensure_ascii=False,
            ),
            wait=True,
        )

    def make_engine(self) -> SyncEngine:
        return SyncEngine(
            WebDavClient(), self.config, self.local_dir, self.store, self.policy
        )

    def sync_now(self) -> SyncReport:
        return self.make_engine().run()

    def sync_async(self) -> None:
        def worker() -> None:
            try:
                text = self.sync_now().summary()
            except Exception as exc:  # noqa: BLE001
                text = f"同步失败：{exc}"
            if self.on_status is not None:
                self.on_status(text)

        threading.Thread(target=worker, name="gsp-dav-sync", daemon=True).start()

    def config_url(self) -> str:
        return self.config.server_url if self.config else ""

    def config_user(self) -> str:
        return self.config.username if self.config else ""

    def config_password(self) -> str:
        return self.config.password if self.config else ""
