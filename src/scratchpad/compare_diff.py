"""文档对比的纯逻辑（不依赖 GTK，便于单测）。

逐行差异（1A）由 `difflib.SequenceMatcher` 计算，两侧行按 opcode 对齐补空行，
使左右两栏行数恒等、行号一一对应，从而滚动可按比例精确联动（1A+C）。

行类型：
- equal  ：两侧相同
- delete ：仅左侧有（右侧补 empty 占位）
- insert ：仅右侧有（左侧补 empty 占位）
- empty  ：对齐占位行
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field


@dataclass(frozen=True)
class DiffRow:
    text: str
    kind: str  # equal | delete | insert | empty
    line_no: int | None = None  # 该侧原始 1 基行号；empty 为 None


@dataclass
class DiffResult:
    left: list[DiffRow] = field(default_factory=list)
    right: list[DiffRow] = field(default_factory=list)
    added: int = 0
    removed: int = 0
    replaced: int = 0

    @property
    def summary(self) -> str:
        return f"新增 {self.added} 行 · 删除 {self.removed} 行 · 修改 {self.replaced} 处"


def split_lines(text: str) -> list[str]:
    """按行切分，统一 CRLF / CR 为 LF，去掉末尾换行符（与文本编辑器行号一致）。"""
    if not text:
        return []
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if norm.endswith("\n"):
        norm = norm[:-1]
    return norm.split("\n")


def build_diff(left_text: str, right_text: str) -> DiffResult:
    """逐行对比并生成左右对齐的行列表；两侧行数恒等。"""
    left_lines = split_lines(left_text)
    right_lines = split_lines(right_text)
    result = DiffResult()
    matcher = difflib.SequenceMatcher(None, left_lines, right_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                result.left.append(DiffRow(left_lines[i1 + k], "equal", i1 + k + 1))
                result.right.append(DiffRow(right_lines[j1 + k], "equal", j1 + k + 1))
        elif tag == "delete":
            for k in range(i1, i2):
                result.left.append(DiffRow(left_lines[k], "delete", k + 1))
                result.right.append(DiffRow("", "empty"))
            result.removed += i2 - i1
        elif tag == "insert":
            for k in range(j1, j2):
                result.left.append(DiffRow("", "empty"))
                result.right.append(DiffRow(right_lines[k], "insert", k + 1))
            result.added += j2 - j1
        elif tag == "replace":
            # 修改段按行配对：两侧分别标 delete / insert，多出的一侧补 empty 占位
            n = max(i2 - i1, j2 - j1)
            for k in range(n):
                li = i1 + k
                rj = j1 + k
                if li < i2:
                    result.left.append(DiffRow(left_lines[li], "delete", li + 1))
                    result.removed += 1
                else:
                    result.left.append(DiffRow("", "empty"))
                if rj < j2:
                    result.right.append(DiffRow(right_lines[rj], "insert", rj + 1))
                    result.added += 1
                else:
                    result.right.append(DiffRow("", "empty"))
            result.replaced += 1
    assert len(result.left) == len(result.right)
    return result


def extract_hunks(rows: list[DiffRow]) -> list[tuple[int, int]]:
    """差异块提取：对齐行表中连续非 equal 段的行索引区间 [start, end)。

    「跳转差异」与「只看差异」共用的定位基础；left 行表即可代表整块
    （equal 两侧行一致，delete/insert/empty 段左右成对出现）。
    """
    hunks: list[tuple[int, int]] = []
    start: int | None = None
    for i, row in enumerate(rows):
        if row.kind != "equal":
            if start is None:
                start = i
        elif start is not None:
            hunks.append((start, i))
            start = None
    if start is not None:
        hunks.append((start, len(rows)))
    return hunks


def filter_rows_context(
    result: DiffResult, context: int = 3
) -> tuple[list[DiffRow], list[DiffRow]]:
    """只看差异：两侧联合过滤，仅保留差异块及其上下各 context 行。

    按**同一份行索引集合**分别取左右行，对齐关系（两侧行数恒等、行号
    对应）不破坏；相邻差异块间隔 ≤ 2*context 时合并为一个保留区间
    （git diff -U 风格）。无差异时原样返回。行号仍为原始 1 基行号。
    """
    hunks = extract_hunks(result.left)
    if not hunks:
        return list(result.left), list(result.right)
    ranges: list[tuple[int, int]] = []
    cs, ce = hunks[0]
    for s, e in hunks[1:]:
        if s - ce <= 2 * context:
            ce = max(ce, e)
        else:
            ranges.append((cs, ce))
            cs, ce = s, e
    ranges.append((cs, ce))
    n = len(result.left)
    keep: set[int] = set()
    for s, e in ranges:
        keep.update(range(max(0, s - context), min(n, e + context)))
    ordered = sorted(keep)
    return [result.left[i] for i in ordered], [result.right[i] for i in ordered]


def read_document_text(path, *, max_bytes: int = 20 * 1024 * 1024) -> str:
    """读取磁盘文本文件：依次尝试 UTF-8(BOM) / GB18030 / UTF-16，失败按替换解码。"""
    from pathlib import Path

    raw = Path(path).read_bytes()[:max_bytes]
    for enc in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")
