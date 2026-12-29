"""Goto Anything 的纯逻辑（不依赖 GTK，便于单测）。

- fuzzy_score：子序列模糊匹配 + 连续 / 词边界 / 前缀加权（纯 Python，无外部依赖）；
- rank_items：按得分降序排名，空查询返回默认顺序前 limit 条；
- collect_doc_items / collect_dir_items：两个数据源（笔记库 + 可选项目目录），
  目录遍历复用 fssearch.iter_files（编码/格式白名单与跳过目录策略一致）。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import fssearch

_BOUNDARY = set("/\\._- :;()[]{}")


@dataclass(frozen=True)
class GotoItem:
    label: str
    detail: str
    kind: str  # "doc" | "file"
    target: str  # doc_id 或文件绝对路径


def fuzzy_score(query: str, candidate: str) -> int | None:
    """返回模糊匹配分（越高越相关）；字符不构成子序列时返回 None。"""
    q = query.strip().lower()
    if not q:
        return 0
    c = candidate.lower()
    total = 0
    prev = -2
    ci = 0
    for ch in q:
        found = -1
        best = None
        # 在一段合理窗口内挑最优匹配点（就近 + 词边界/连续优先），避免贪心错失高分
        for k in range(ci, min(len(c), ci + 64)):
            if c[k] != ch:
                continue
            score = 1
            if k == prev + 1:
                score += 12
            if k == 0:
                score += 10
            elif c[k - 1] in _BOUNDARY:
                score += 8
            score -= min(6, k - ci)
            if best is None or score > best[0]:
                best = (score, k)
            if k == prev + 1:
                break  # 连续匹配已是局部最优
        if best is None:
            return None
        gain, found = best
        total += gain
        prev = found
        ci = found + 1
    return total - len(c) // 20


def rank_items(query: str, items: list[GotoItem], *, limit: int = 60) -> list[GotoItem]:
    """按模糊分降序排名；同分按标签长度、字典序稳定排序。"""
    q = (query or "").strip()
    if not q:
        return list(items[:limit])
    scored = []
    for idx, item in enumerate(items):
        s = fuzzy_score(q, item.label)
        if s is None:
            s = fuzzy_score(q, item.label + " " + item.detail)
        if s is not None:
            scored.append((-s, len(item.label), item.label.lower(), idx, item))
    scored.sort(key=lambda t: t[:4])
    return [t[4] for t in scored[:limit]]


def collect_doc_items(docs) -> list[GotoItem]:
    """笔记库全部文档 → 候选项。"""
    return [
        GotoItem(
            label=d.title or "未命名",
            detail=f"笔记库 · {d.format.upper()}",
            kind="doc",
            target=d.id,
        )
        for d in docs
    ]


def collect_dir_items(root: Path, *, max_files: int = 8000) -> list[GotoItem]:
    """项目目录下的文本文件 → 候选项（相对路径为标签，绝对路径为 target）。"""
    items: list[GotoItem] = []
    try:
        for path in fssearch.iter_files(root):
            if len(items) >= max_files:
                break
            try:
                rel = path.relative_to(root).as_posix()
            except ValueError:
                rel = path.name
            try:
                abs_path = str(path.resolve())
            except OSError:
                abs_path = str(path)
            items.append(
                GotoItem(label=rel, detail=f"项目目录 · {root}", kind="file", target=abs_path)
            )
    except OSError:
        pass
    return items
