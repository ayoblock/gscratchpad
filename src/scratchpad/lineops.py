"""行操作纯逻辑（不依赖 GTK，便于单测）。

所有函数只处理「整行列表」：输入为 `text.split("\\n")` 得到的行列表（不含末尾
换行），输出为新的行列表与光标应落的行号，不修改传入列表，不做任何 GTK 操作。
缓冲区改动时的 iter 展开、选区处理、撤销分组由 editor.apply_line_op 负责。

语义约定（勿破坏）：
- 行号一律 0 基，span=(start, end) 为闭区间；
- duplicate / delete / move-up / move-down / split / join / insert-above /
  insert-below 作用于选区覆盖的整行，无选区时退化为光标所在行；
- dedup / blank / sort / add-line-numbers / strip-lines 作用于选区覆盖的整行，
  无选区时作用于全文；
- 去重保留首次出现的行（整行精确相等才算重复）；空行指 strip() == "" 的行；
- 合并选取行：逐行 strip() 后跳过空行，以单个空格连接；
- 按字数排序的「字数」为行内字符数（Unicode 码点数，len(line)）；
- 排序稳定：键值相同的行保持原有相对顺序（随机排序除外）。
"""

from __future__ import annotations

import random

LINE_OPS = (
    "duplicate",
    "delete",
    "move-up",
    "move-down",
    "split",
    "join",
    "insert-above",
    "insert-below",
    "dedup",
    "blank",
    "sort",
    "add-line-numbers",
    "strip-lines",
)

SORT_MODES = (
    "case-asc",
    "case-desc",
    "icase-asc",
    "icase-desc",
    "length-asc",
    "length-desc",
    "random",
)

SORT_LABELS: dict[str, str] = {
    "case-asc": "分大小写升序",
    "case-desc": "分大小写降序",
    "icase-asc": "不分大小写升序",
    "icase-desc": "不分大小写降序",
    "length-asc": "按字数升序",
    "length-desc": "按字数降序",
    "random": "随机排序",
}


def duplicate_span(lines: list[str], start: int, end: int) -> tuple[list[str], int]:
    """把 [start, end] 行复制一份紧接其后；光标落在复制块首行。"""
    block = lines[start : end + 1]
    return lines[: end + 1] + block + lines[end + 1 :], start


def delete_span(lines: list[str], start: int, end: int) -> tuple[list[str], int]:
    """删除 [start, end] 行；全文删空时保留一个空行，光标落在删除处。"""
    new = lines[:start] + lines[end + 1 :]
    if not new:
        new = [""]
    return new, min(start, len(new) - 1)


def move_up(lines: list[str], start: int, end: int) -> tuple[list[str], int] | None:
    """把 [start, end] 行整体上移一行（与上一行交换）；已在顶返回 None。"""
    if start <= 0:
        return None
    prev = lines[start - 1]
    new = lines[: start - 1] + lines[start : end + 1] + [prev] + lines[end + 1 :]
    return new, start - 1


def move_down(lines: list[str], start: int, end: int) -> tuple[list[str], int] | None:
    """把 [start, end] 行整体下移一行（与下一行交换）；已在底返回 None。"""
    if end >= len(lines) - 1:
        return None
    nxt = lines[end + 1]
    new = lines[:start] + [nxt] + lines[start : end + 1] + lines[end + 2 :]
    return new, start + 1


def split_line(lines: list[str], line: int, offset: int) -> tuple[list[str], int]:
    """在指定行的字符偏移处断成两行；光标落在新行行首。"""
    text = lines[line]
    off = max(0, min(offset, len(text)))
    new = lines[:line] + [text[:off], text[off:]] + lines[line + 1 :]
    return new, line + 1


def join_lines(lines: list[str], start: int, end: int) -> tuple[list[str], int] | None:
    """把 [start, end] 行合并为一行；单行时连带下一行，已是末行返回 None。"""
    if start == end:
        if end >= len(lines) - 1:
            return None
        end += 1
    block = [s.strip() for s in lines[start : end + 1]]
    joined = " ".join(s for s in block if s)
    new = lines[:start] + [joined] + lines[end + 1 :]
    return new, start


def insert_blank(
    lines: list[str], at_line: int, position: str
) -> tuple[list[str], int]:
    """在指定行的上方或下方插入空行；光标落在新空行。"""
    if position == "above":
        return lines[:at_line] + [""] + lines[at_line:], at_line
    return lines[: at_line + 1] + [""] + lines[at_line + 1 :], at_line + 1


def dedup_lines(lines: list[str]) -> list[str]:
    """保留首次出现的行，删除后续精确重复的行。"""
    seen: set[str] = set()
    out: list[str] = []
    for line in lines:
        if line in seen:
            continue
        seen.add(line)
        out.append(line)
    return out


def remove_blank_lines(lines: list[str]) -> list[str]:
    """删除所有空行（含纯空白行）；全部删空时保留一个空行。"""
    out = [line for line in lines if line.strip()]
    return out if out else [""]


def sort_lines(
    lines: list[str], mode: str, *, rng: random.Random | None = None
) -> list[str]:
    """按指定模式排序；未知 mode 原样返回。"""
    if mode == "case-asc":
        return sorted(lines)
    if mode == "case-desc":
        return sorted(lines, reverse=True)
    if mode == "icase-asc":
        return sorted(lines, key=str.casefold)
    if mode == "icase-desc":
        return sorted(lines, key=str.casefold, reverse=True)
    if mode == "length-asc":
        return sorted(lines, key=len)
    if mode == "length-desc":
        return sorted(lines, key=len, reverse=True)
    if mode == "random":
        out = list(lines)
        (rng or random).shuffle(out)
        return out
    return list(lines)


def add_line_numbers(lines: list[str], start: int, end: int) -> tuple[list[str], int]:
    """在 [start, end] 行前加行号 `N. `；N 为该行的 1 基文档绝对行号。

    选区首行是第 K 行就从 K 起编号；无选区时 _line_span 返回 (0, len-1)，
    即从全文首行 1 起编号。空行同样加行号，保持行号与文档行一一对应。
    """
    out = list(lines)
    for i in range(start, end + 1):
        out[i] = f"{i + 1}. {out[i]}"
    return out, start


def strip_lines(lines: list[str], start: int, end: int) -> tuple[list[str], int]:
    """删除 [start, end] 行首尾空白（str.strip）；返回目标光标行。"""
    out = list(lines)
    for i in range(start, end + 1):
        out[i] = out[i].strip()
    return out, start


def transform(
    op: str,
    lines: list[str],
    span: tuple[int, int],
    *,
    arg: str = "",
    offset: int = 0,
    rng: random.Random | None = None,
) -> tuple[list[str], int] | None:
    """行操作统一入口。span=(start,end) 闭区间；返回 (新行列表, 目标光标行)。

    返回 None 表示无需改动（如顶行上移、末行合并、未知操作）。
    """
    start, end = span
    start = max(0, min(start, len(lines) - 1))
    end = max(start, min(end, len(lines) - 1))
    if op == "duplicate":
        return duplicate_span(lines, start, end)
    if op == "delete":
        return delete_span(lines, start, end)
    if op == "move-up":
        return move_up(lines, start, end)
    if op == "move-down":
        return move_down(lines, start, end)
    if op == "split":
        return split_line(lines, start, offset)
    if op == "join":
        return join_lines(lines, start, end)
    if op == "insert-above":
        return insert_blank(lines, start, "above")
    if op == "insert-below":
        return insert_blank(lines, end, "below")
    if op == "dedup":
        return lines[:start] + dedup_lines(lines[start : end + 1]) + lines[end + 1 :], start
    if op == "blank":
        return (
            lines[:start] + remove_blank_lines(lines[start : end + 1]) + lines[end + 1 :],
            start,
        )
    if op == "sort":
        return (
            lines[:start]
            + sort_lines(lines[start : end + 1], arg, rng=rng)
            + lines[end + 1 :],
            start,
        )
    if op == "add-line-numbers":
        numbered, cursor = add_line_numbers(lines, start, end)
        return numbered, cursor
    if op == "strip-lines":
        stripped, cursor = strip_lines(lines, start, end)
        return stripped, cursor
    return None
