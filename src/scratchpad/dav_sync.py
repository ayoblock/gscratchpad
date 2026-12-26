# -*- coding: utf-8 -*-
"""WebDAV 双向同步引擎（对齐 /home/cng/WorkBuddy/zibsolk 同方案）。

判据：ETag 三态基线（base 记录上次同步完成时两端的样子），时间戳仅快筛；
内容等价用字节 SHA-256 前 32 位 hex 比对，避免编码/换行归一化制造伪冲突。
同步域 = 本地目录（递归含子目录） ↔ WebDAV 配置 root（同名相对路径递归镜像）；
同步键为相对 POSIX 路径（如 "sub/a.md"）。
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .dav_client import Entry, WebDavClient, WebDavConfig, WebDavConflictException
from .store import Store

CONFLICT_MARK = ".conflict-"
MTIME_TOLERANCE_MS = 2000
DIGEST_BUFFER = 64 * 1024


@dataclass
class SyncReport:
    scanned: int = 0
    pushed: int = 0
    pulled: int = 0
    conflicts: int = 0
    deleted_local: int = 0
    deleted_remote: int = 0
    unchanged: int = 0
    errors: list[str] = field(default_factory=list)
    skipped_reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.skipped_reason is None and not self.errors

    def summary(self) -> str:
        if self.skipped_reason:
            return self.skipped_reason
        if self.scanned == 0:
            return "同步目录为空"
        s = (f"扫描 {self.scanned} · 上传 {self.pushed} · 下载 {self.pulled}"
             f" · 冲突 {self.conflicts}")
        if self.deleted_local or self.deleted_remote:
            s += f" · 删除 本地{self.deleted_local}/远端{self.deleted_remote}"
        if self.unchanged:
            s += f" · 未变 {self.unchanged}"
        if self.errors:
            s += f" · 失败 {len(self.errors)}\n{self.errors[0]}"
        return s


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:32]


def normalize_etag(value: str | None) -> str | None:
    if not value:
        return None
    return value.strip().removeprefix("W/").strip('" ') or None


def is_conflict_name(name: str) -> bool:
    return CONFLICT_MARK in name


def conflict_name(name: str) -> str:
    dot = name.rfind(".")
    base, ext = (name[:dot], name[dot:]) if dot > 0 else (name, "")
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{base}{CONFLICT_MARK}{stamp}{ext}"


class SyncEngine:
    def __init__(self, client: WebDavClient, config: WebDavConfig | None,
                 local_dir: Path | None, library: Store,
                 policy: str = "KEEP_BOTH"):
        self.client = client
        self.config = config
        self.local_dir = Path(local_dir) if local_dir else None
        self.library = library
        self.policy = policy
        self._mutex = threading.Lock()

    def run(self) -> SyncReport:
        with self._mutex:
            return self._run_locked()

    def _run_locked(self) -> SyncReport:
        if not self.config or not self.config.server_url:
            return SyncReport(skipped_reason="未配置 WebDAV 服务器")
        if self.local_dir is None or not self.local_dir.is_dir():
            return SyncReport(skipped_reason="未选择同步目录")
        cfg = self.config
        local_dir = self.local_dir

        local_files = self._local_walk(local_dir)
        try:
            remote_files = self._remote_walk(cfg)
        except Exception as e:
            return SyncReport(errors=[f"远端列举失败：{e}"])
        base = self.library.all_sync_states()
        names = sorted(set(local_files) | set(remote_files) | set(base))
        report = SyncReport(scanned=len(names))

        for name in names:
            state = base.get(name)
            local = local_files.get(name)
            remote = remote_files.get(name)
            try:
                if local and remote:
                    report = self._sync_both(cfg, local_dir, name, local, remote, state, report)
                elif local:
                    report = self._sync_local_only(cfg, name, local, state, report)
                elif remote:
                    report = self._sync_remote_only(cfg, local_dir, name, remote, state, report)
                else:
                    self.library.remove_sync_state(name)
            except Exception as e:
                report.errors.append(f"{name}：{e}")
        if report.deleted_local:
            self._prune_empty_dirs(local_dir)
        return report

    # ---- 递归列举（同步键 = 相对 POSIX 路径） ----
    def _local_walk(self, local_dir: Path) -> dict[str, Path]:
        out: dict[str, Path] = {}
        for p in local_dir.rglob("*"):
            rel = p.relative_to(local_dir)
            if any(part.startswith(".") for part in rel.parts):
                continue  # 隐藏文件/目录（含 .git、tmp 产物）整枝跳过
            if p.is_file() and not is_conflict_name(p.name):
                out[rel.as_posix()] = p
        return out

    def _remote_walk(self, cfg) -> dict[str, Entry]:
        out: dict[str, Entry] = {}
        stack: list[str] = [""]
        seen: set[str] = set()
        while stack:
            cur = stack.pop()
            for e in self.client.list(cfg, cur):
                rel = f"{cur}/{e.name}" if cur else e.name
                if e.is_dir:
                    if rel not in seen:
                        seen.add(rel)
                        stack.append(rel)
                elif e.name and not is_conflict_name(e.name):
                    out[rel] = e
        return out

    def _prune_empty_dirs(self, local_dir: Path) -> None:
        """删除传播后清理空的本地子目录（由深到浅，仅空目录可移除）。"""
        for d in sorted((p for p in local_dir.rglob("*") if p.is_dir()),
                        key=lambda p: len(p.parts), reverse=True):
            rel = d.relative_to(local_dir)
            if any(part.startswith(".") for part in rel.parts):
                continue
            try:
                d.rmdir()
            except OSError:
                pass

    # ---- 单文件状态基线 ----
    def _state(self, name: str, local: Path | None, remote: Entry | None,
               etag: str | None, local_hash: str | None, action: str) -> dict:
        import time
        st = local.stat() if local and local.exists() else None
        return {
            "local_uri": str(local) if local else "",
            "base_etag": normalize_etag(etag),
            "base_local_hash": local_hash,
            "base_local_size": st.st_size if st else None,
            "base_local_mtime": int(st.st_mtime * 1000) if st else None,
            "base_remote_size": remote.size if remote else None,
            "base_remote_mtime": remote.last_modified if remote else None,
            "last_sync_at": int(time.time() * 1000),
            "last_action": action,
        }

    def _local_unchanged_quick(self, state: dict | None, local: Path) -> bool:
        if not state:
            return False
        if state.get("base_local_size") is None or state.get("base_local_mtime") is None:
            return False
        import time
        if time.time() * 1000 - (state.get("last_sync_at") or 0) < MTIME_TOLERANCE_MS:
            return False
        st = local.stat()
        return (state["base_local_size"] == st.st_size and
                state["base_local_mtime"] == int(st.st_mtime * 1000))

    def _remote_changed_since(self, state: dict | None, remote: Entry) -> bool:
        if not state:
            return True
        base_etag = state.get("base_etag")
        rem_etag = normalize_etag(remote.etag)
        if base_etag and rem_etag:
            return base_etag != rem_etag
        size_changed = (state.get("base_remote_size") is not None and
                        state["base_remote_size"] != remote.size)
        br, rr = state.get("base_remote_mtime"), remote.last_modified
        mtime_changed = (br is not None and rr is not None and abs(br - rr) > MTIME_TOLERANCE_MS)
        return size_changed or mtime_changed

    def _local_digest(self, local: Path) -> str:
        h = hashlib.sha256()
        with local.open("rb") as f:
            while True:
                chunk = f.read(DIGEST_BUFFER)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()[:32]

    def _write_local(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)  # 递归拉取时自动建父目录
        tmp = path.parent / f".{path.name}.zibsolk-tmp"
        tmp.write_bytes(data)
        tmp.replace(path)

    # ---- 三种同步分支 ----
    def _sync_both(self, cfg, root: Path, name: str, local: Path, remote: Entry,
                   state: dict | None, report: SyncReport) -> SyncReport:
        quick = self._local_unchanged_quick(state, local)
        local_hash = (state.get("base_local_hash") or self._local_digest(local)) if quick else self._local_digest(local)
        local_changed = False if quick else (state.get("base_local_hash") != local_hash if state else True)
        remote_changed = self._remote_changed_since(state, remote)

        if not local_changed and not remote_changed:
            report.unchanged += 1
            return report
        if local_changed and not remote_changed:
            data = local.read_bytes()
            try:
                etag = self.client.put(cfg, name, data, state.get("base_etag") if state else None)
            except WebDavConflictException:
                latest = self.client.stat(cfg, name)
                if latest is None:
                    etag = self.client.put(cfg, name, data, None)
                else:
                    return self._resolve_conflict(cfg, root, name, local, data, local_hash,
                                                  latest, self.client.get(cfg, name), report)
            self.library.put_sync_state(name, self._state(name, local, remote, etag, local_hash, "PUSH"))
            report.pushed += 1
            return report
        if not local_changed and remote_changed:
            return self._pull(cfg, name, local, remote, report)

        # 两侧都改
        remote_bytes = self.client.get(cfg, name)
        if digest_bytes(remote_bytes) == local_hash:
            self.library.put_sync_state(name, self._state(name, local, remote, remote.etag, local_hash, "RESOLVED"))
            report.unchanged += 1
            return report
        return self._resolve_conflict(cfg, root, name, local, local.read_bytes(), local_hash,
                                      remote, remote_bytes, report)

    def _sync_local_only(self, cfg, name: str, local: Path,
                         state: dict | None, report: SyncReport) -> SyncReport:
        quick = self._local_unchanged_quick(state, local)
        local_hash = (state.get("base_local_hash") or self._local_digest(local)) if quick else self._local_digest(local)
        had_remote = bool(state and state.get("base_etag"))
        local_changed = False if quick else (state.get("base_local_hash") != local_hash if state else True)
        if not had_remote:
            etag = self.client.put(cfg, name, local.read_bytes(), None)
            self.library.put_sync_state(name, self._state(name, local, None, etag, local_hash, "PUSH"))
            report.pushed += 1
            return report
        if not local_changed:
            local.unlink(missing_ok=True)
            self.library.remove_sync_state(name)
            report.deleted_local += 1
            return report
        etag = self.client.put(cfg, name, local.read_bytes(), None)
        self.library.put_sync_state(name, self._state(name, local, None, etag, local_hash, "PUSH"))
        report.pushed += 1
        report.conflicts += 1
        return report

    def _sync_remote_only(self, cfg, root: Path, name: str, remote: Entry,
                          state: dict | None, report: SyncReport) -> SyncReport:
        data = self.client.get(cfg, name)
        if state is None:
            local = root / name
            self._write_local(local, data)
            self.library.put_sync_state(name, self._state(name, local, remote, remote.etag,
                                                         digest_bytes(data), "PULL"))
            report.pulled += 1
            return report
        if not self._remote_changed_since(state, remote):
            self.client.delete(cfg, name)
            self.library.remove_sync_state(name)
            report.deleted_remote += 1
            return report
        local = root / name
        self._write_local(local, data)
        self.library.put_sync_state(name, self._state(name, local, remote, remote.etag,
                                                     digest_bytes(data), "PULL"))
        report.pulled += 1
        report.conflicts += 1
        return report

    def _pull(self, cfg, name: str, local: Path, remote: Entry, report: SyncReport) -> SyncReport:
        data = self.client.get(cfg, name)
        self._write_local(local, data)
        self.library.put_sync_state(name, self._state(name, local, remote, remote.etag,
                                                     digest_bytes(data), "PULL"))
        report.pulled += 1
        return report

    def _resolve_conflict(self, cfg, root: Path, name: str, local: Path,
                          local_bytes: bytes, local_hash: str, remote: Entry,
                          remote_bytes: bytes, report: SyncReport) -> SyncReport:
        if self.policy == "REMOTE_WINS":
            self._write_local(local, remote_bytes)
            self.library.put_sync_state(name, self._state(name, local, remote, remote.etag,
                                                         digest_bytes(remote_bytes), "PULL"))
            report.pulled += 1
        elif self.policy == "LOCAL_WINS":
            etag = self.client.put(cfg, name, local_bytes, None)
            self.library.put_sync_state(name, self._state(name, local, remote, etag, local_hash, "PUSH"))
            report.pushed += 1
        else:  # KEEP_BOTH
            copy = conflict_name(name)
            self._write_local(root / copy, local_bytes)
            try:
                self.client.put(cfg, copy, local_bytes, None)
            except Exception:
                pass
            self._write_local(local, remote_bytes)
            self.library.put_sync_state(name, self._state(name, local, remote, remote.etag,
                                                         digest_bytes(remote_bytes), "RESOLVED"))
            report.pulled += 1
        report.conflicts += 1
        return report
