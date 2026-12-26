"""本地文档版本快照（手动保存触发）。

存储形态（文件快照目录）：
    <data_root>/versions/<doc_id>/<YYYYmmdd>-<HHMMSS>-<sha8>.<ext>

规则：
- 每次手动保存（Ctrl+S 写回 / 另存为）把当前全文拍一份快照；
- 内容 SHA-256 前 8 位入文件名，同哈希已存在则跳过（内容未变不重复存）；
- 每文档最多保留 VERSIONS_KEEP 份，超出删除最旧。
"""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import paths

VERSIONS_KEEP = 20

_STEM_RE = re.compile(r"^(\d{8})-(\d{6})-([0-9a-f]{8})$")


def versions_dir() -> Path:
    return paths.versions_dir()


def _doc_dir(doc_id: str) -> Path:
    return versions_dir() / doc_id


def _safe_ext(ext: str) -> str:
    ext = (ext or "txt").strip(". ")
    return ext if re.fullmatch(r"[A-Za-z0-9]{1,12}", ext) else "txt"


@dataclass(frozen=True)
class VersionInfo:
    path: Path
    ts_label: str  # YYYY-MM-DD HH:MM:SS
    size: int


def _parse_stem(path: Path) -> str | None:
    m = _STEM_RE.match(path.stem)
    if not m:
        return None
    d, t, _sha = m.groups()
    return f"{d[:4]}-{d[4:6]}-{d[6:]} {t[:2]}:{t[2:4]}:{t[4:]}"


def snapshot(doc_id: str, text: str, ext: str = "txt") -> Path | None:
    """拍一份快照；内容与既有快照相同（sha8 命中）时跳过，返回 None。"""
    if not doc_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", doc_id):
        return None
    data = text.encode("utf-8")
    sha8 = hashlib.sha256(data).hexdigest()[:8]
    doc_dir = _doc_dir(doc_id)
    doc_dir.mkdir(parents=True, exist_ok=True)
    existing = _latest_by_sha8(doc_dir)
    if sha8 in existing:
        return None
    import datetime as _dt

    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = doc_dir / f"{stamp}-{sha8}.{_safe_ext(ext)}"
    # 同秒不同内容的兜底编号，避免互相覆盖
    n = 1
    while target.exists():
        target = doc_dir / f"{stamp}-{n:02d}-{sha8}.{_safe_ext(ext)}"
        n += 1
    target.write_bytes(data)
    _enforce_limit(doc_dir)
    return target


def _latest_by_sha8(doc_dir: Path) -> set[str]:
    return {p.stem.split("-")[-1] for p in doc_dir.glob("*") if p.is_file()}


def list_versions(doc_id: str) -> list[VersionInfo]:
    """按时间倒序列出某文档的全部快照（同秒内按创建顺序）。"""
    doc_dir = _doc_dir(doc_id)
    if not doc_dir.is_dir():
        return []
    out: list[VersionInfo] = []
    for p in doc_dir.glob("*"):
        if not p.is_file():
            continue
        label = _parse_stem(p)
        if label is None:
            continue
        out.append(VersionInfo(path=p, ts_label=label, size=p.stat().st_size))
    out.sort(key=lambda it: (it.path.stat().st_mtime, it.path.name), reverse=True)
    return out


def read_version(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace")


def _enforce_limit(doc_dir: Path) -> None:
    files = [p for p in doc_dir.glob("*") if p.is_file() and _parse_stem(p)]
    files.sort(key=lambda p: (p.stat().st_mtime, p.name))  # 创建顺序（同秒内可靠）
    overflow = len(files) - VERSIONS_KEEP
    if overflow <= 0:
        return
    for p in files[:overflow]:
        try:
            p.unlink()
        except OSError:
            pass


def remove_doc(doc_id: str) -> None:
    """文档删除时连带清理其快照目录（目录不存在则忽略）。"""
    doc_dir = _doc_dir(doc_id)
    if doc_dir.is_dir():
        shutil.rmtree(doc_dir, ignore_errors=True)


def sweep_missing(known_ids: set[str]) -> int:
    """清理快照目录里已无对应文档的孤儿目录（批量清除后调用），返回清理数。"""
    root = versions_dir()
    if not root.is_dir():
        return 0
    removed = 0
    for child in root.iterdir():
        if child.is_dir() and child.name not in known_ids:
            shutil.rmtree(child, ignore_errors=True)
            removed += 1
    return removed
