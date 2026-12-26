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
