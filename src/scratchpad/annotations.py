"""自用行 / 段批注（审阅备注）的纯逻辑与持久化（不依赖 GTK，便于单测）。

- 每条批注锚定到文档的某一行：line（0 基行号）+ anchor（该行原文片段）；
- 正文增删导致行号漂移时，按 anchor 文本在全文重定位（精确匹配优先、
  就近取最接近原行号者），找不到则钳制到合法行号，批注不丢失；
- 全部批注以 JSON 存于 store 的单一 meta key，随应用数据一起备份 / 同步，
  不改动 SQLite 表结构，落盘恒为纯文本正文（批注是元数据，不写进文档）。
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass

META_KEY = "annotations_v1"


@dataclass
class Annotation:
    id: str
    doc_id: str
    line: int
    anchor: str
    text: str
    created_at: float


def make(doc_id: str, line: int, anchor: str, text: str) -> Annotation:
    return Annotation(
        id=uuid.uuid4().hex[:8],
        doc_id=doc_id,
        line=max(0, line),
        anchor=anchor[:120],
        text=text.strip(),
        created_at=time.time(),
    )


def relocate(annotations: list[Annotation], lines: list[str]) -> list[Annotation]:
    """按 anchor 文本重定位行号，返回新的批注列表（不修改入参）。"""
    n = len(lines)
    if n == 0:
        return []
    # anchor 精确匹配的候选行
    by_text: dict[str, list[int]] = {}
    for i, text in enumerate(lines):
        by_text.setdefault(text, []).append(i)
    out: list[Annotation] = []
    for a in annotations:
        line = a.line
        candidates = by_text.get(a.anchor) if a.anchor else None
        if candidates:
            line = min(candidates, key=lambda c: abs(c - a.line))
        elif line >= n:
            line = n - 1
        line = max(0, min(line, n - 1))
        out.append(Annotation(a.id, a.doc_id, line, a.anchor, a.text, a.created_at))
    return out


def for_doc(raw: str | None, doc_id: str) -> list[Annotation]:
    """从 meta JSON 读出某文档的批注列表。"""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return []
    if not isinstance(data, dict):
        return []
    items = data.get(doc_id, [])
    if not isinstance(items, list):
        return []
    out: list[Annotation] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            out.append(
                Annotation(
                    id=str(item.get("id") or uuid.uuid4().hex[:8]),
                    doc_id=doc_id,
                    line=max(0, int(item.get("line", 0))),
                    anchor=str(item.get("anchor", "")),
                    text=str(item.get("text", "")),
                    created_at=float(item.get("created_at", 0)),
                )
            )
        except (TypeError, ValueError):
            continue
    return out


def upsert(raw: str | None, annotation: Annotation) -> str:
    """写入或更新一条批注，返回新的 meta JSON。"""
    data = _load(raw)
    items = [x for x in data.get(annotation.doc_id, []) if x["id"] != annotation.id]
    items.append(asdict(annotation))
    items.sort(key=lambda x: (x["line"], x["created_at"]))
    data[annotation.doc_id] = items
    return json.dumps(data, ensure_ascii=False)


def remove(raw: str | None, doc_id: str, ann_id: str) -> str:
    """删除一条批注，返回新的 meta JSON。"""
    data = _load(raw)
    data[doc_id] = [x for x in data.get(doc_id, []) if x["id"] != ann_id]
    if not data[doc_id]:
        data.pop(doc_id, None)
    return json.dumps(data, ensure_ascii=False)


def drop_doc(raw: str | None, doc_id: str) -> str:
    """文档被永久删除时清理其批注。"""
    data = _load(raw)
    data.pop(doc_id, None)
    return json.dumps(data, ensure_ascii=False)


def _load(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}
