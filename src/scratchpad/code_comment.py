"""代码注释 / 取消注释的纯逻辑（不依赖 GTK，便于单测）。

定界符优先由调用方从 GtkSource.Language 的 metadata 读取（更贴合实际语言），
本模块提供纯 Python 回退映射与注释切换算法。

语义约定（勿破坏）：
- 行号一律 0 基，span=(start, end) 为闭区间；
- 行注释：判断作用范围内所有非空行是否「都已注释」，全部已注释则统一取消，
  否则给所有未注释的非空行加注释；前缀插在缩进之后，空行不动；
- 块注释：语言无行注释但有块注释（HTML / CSS / XML / Markdown 等）时使用；
  选区首尾包 block_start / block_end，已整体被块注释包裹则剥离；
- 两者都没有（如 JSON / 纯文本）返回原样，不改动。
"""

from __future__ import annotations

# (line_prefix, block_start, block_end)，None 表示不支持
FALLBACK_DELIMITERS: dict[str, tuple[str | None, str | None, str | None]] = {
    "python": ("#", None, None),
    "sh": ("#", None, None),
    "yaml": ("#", None, None),
    "ini": (";", None, None),
    "sql": ("--", None, None),
    "c": ("//", "/*", "*/"),
    "cpp": ("//", "/*", "*/"),
    "js": ("//", "/*", "*/"),
    "ts": ("//", "/*", "*/"),
    "java": ("//", "/*", "*/"),
    "go": ("//", "/*", "*/"),
    "rust": ("//", "/*", "*/"),
    "css": (None, "/*", "*/"),
    "html": (None, "<!--", "-->"),
    "xml": (None, "<!--", "-->"),
    "kml": (None, "<!--", "-->"),
    "markdown": (None, "<!--", "-->"),
    "tex": ("%", None, None),
}


def delimiters_for_lang(lang_id: str) -> tuple[str | None, str | None, str | None]:
    """按语言 id 返回注释定界符；未知语言返回 (None, None, None)。"""
    return FALLBACK_DELIMITERS.get(lang_id or "", (None, None, None))


def _split_indent(line: str) -> tuple[str, str]:
    stripped = line.lstrip()
    return line[: len(line) - len(stripped)], stripped


def toggle_line_comment(
    lines: list[str], start: int, end: int, prefix: str
) -> tuple[list[str], int]:
    """对 [start, end] 行统一加 / 去行注释，返回 (新行列表, 目标光标行)。"""
    out = list(lines)
    if not prefix:
        return out, start
    idxs = [i for i in range(start, end + 1) if i < len(out) and out[i].strip()]
    if not idxs:
        return out, start
    all_commented = all(_split_indent(out[i])[1].startswith(prefix) for i in idxs)
    for i in idxs:
        indent, body = _split_indent(out[i])
        if all_commented:
            rest = body[len(prefix) :]
            if rest.startswith(" "):
                rest = rest[1:]
            out[i] = indent + rest
        elif not body.startswith(prefix):
            out[i] = f"{indent}{prefix} {body}"
    return out, start


def toggle_block_comment(
    lines: list[str], start: int, end: int, block_start: str, block_end: str
) -> tuple[list[str], int]:
    """对 [start, end] 行加 / 去块注释，返回 (新行列表, 目标光标行)。"""
    out = list(lines)
    if not block_start or not block_end or start >= len(out) or end >= len(out):
        return out, start
    first = out[start]
    last = out[end]
    first_indent, first_body = _split_indent(first)
    last_body = last.rstrip()
    last_tail = last[len(last_body) :]

    if start == end:
        stripped = first.strip()
        if stripped.startswith(block_start) and stripped.endswith(block_end) and len(stripped) >= len(block_start) + len(block_end):
            core = stripped[len(block_start) : len(stripped) - len(block_end)].strip()
            out[start] = first_indent + core
        else:
            out[start] = f"{first_indent}{block_start} {first_body.strip()} {block_end}"
        return out, start

    commented = first_body.startswith(block_start) and last_body.endswith(block_end)
    if commented:
        rest = first_body[len(block_start) :]
        if rest.startswith(" "):
            rest = rest[1:]
        out[start] = first_indent + rest
        head = last_body[: len(last_body) - len(block_end)]
        if head.endswith(" "):
            head = head[:-1]
        out[end] = head + last_tail
    else:
        out[start] = (
            f"{first_indent}{block_start} {first_body}" if first_body else f"{first_indent}{block_start}"
        )
        out[end] = f"{last_body} {block_end}{last_tail}"
    return out, start


def toggle_comment(
    lines: list[str],
    start: int,
    end: int,
    delimiters: tuple[str | None, str | None, str | None],
) -> tuple[list[str], int]:
    """统一入口：有行注释用行注释，否则退回块注释，均无则原样返回。"""
    start = max(0, min(start, max(0, len(lines) - 1)))
    end = max(start, min(end, max(0, len(lines) - 1)))
    line_prefix, block_start, block_end = delimiters
    if line_prefix:
        return toggle_line_comment(lines, start, end, line_prefix)
    if block_start and block_end:
        return toggle_block_comment(lines, start, end, block_start, block_end)
    return list(lines), start
