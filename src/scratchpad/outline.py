"""Markdown 大纲解析（纯逻辑，不依赖 GTK，便于单测）。

只认 CommonMark 真正会渲染成标题的写法，保证大纲条目与预览里的标题一一对应：

- ATX：`# 标题`（`#` 后必须是空格/制表符或行尾；`#标题` 不是标题，渲染器同样不认）
- Setext：文字行下面跟一行 `===` / `---`
- 围栏代码块（``` 或 ~~~）、缩进代码块、HTML 注释里的 `#` 一律跳过
- 图片、链接、强调、行内代码等行内标记会被剥掉，只留纯文本
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# `#` 最多 3 个前导空格；闭合序列（`## 标题 ##`）在 _strip 里处理
_ATX_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
_SETEXT_RE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_INDENT_CODE_RE = re.compile(r"^(?: {4,}|\t)")
# 引用块（`> # 标题`）里的标题同样会被渲染成 h1..h6，先剥掉引用前缀再判断
_QUOTE_RE = re.compile(r"^ {0,3}(?:>[ \t]?)+")

_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_REF_LINK_RE = re.compile(r"\[([^\]]+)\]\[[^\]]*\]")
_CODE_RE = re.compile(r"`([^`]*)`")
_EMPHASIS_RES = (
    re.compile(r"\*\*\*([^*]+)\*\*\*"),
    re.compile(r"\*\*([^*]+)\*\*"),
    re.compile(r"__([^_]+)__"),
    re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)"),
    re.compile(r"(?<!_)_([^_]+)_(?!_)"),
    re.compile(r"~~([^~]+)~~"),
)
_TAG_RE = re.compile(r"<[^>]+>")
_ESCAPE_RE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!])")

# YAML frontmatter：与 markdown_render._FRONTMATTER_RE 同规则（保持同步！）
# ——文档第一行起、以 --- 包围（或 ... 收尾）的块不算标题。否则块内的
# `key: value` 行 + 闭合 `---` 会被误判为 Setext 标题，编辑器侧标题表
# 比预览 DOM 多出条目、序号整体错位（1.18.32 修复「同步跳到下一级标题」）。
_FRONTMATTER_RE = re.compile(
    r"\A---[ \t]*\r?\n(.*?\r?\n)?(?:---|\.\.\.)[ \t]*(?:\r?\n|$)", re.DOTALL
)


@dataclass(frozen=True)
class Heading:
    """一个标题：`index` 是它在渲染结果中的序号（与 h1..h6 的 DOM 顺序一致）。"""

    index: int
    level: int
    text: str
    line: int  # 1 基行号：ATX 是标题自身所在行，Setext 是文字行


def plain_text(text: str) -> str:
    """剥掉行内标记，得到给人看的标题文字。"""
    value = _LINK_RE.sub(r"\1", text)
    value = _REF_LINK_RE.sub(r"\1", value)
    value = _CODE_RE.sub(r"\1", value)
    for pattern in _EMPHASIS_RES:
        value = pattern.sub(r"\1", value)
    value = _TAG_RE.sub("", value)
    value = _ESCAPE_RE.sub(r"\1", value)
    return " ".join(value.split())


def parse_headings(text: str) -> list[Heading]:
    """按出现顺序返回标题列表；空文本/无标题返回空列表。"""
    if not text:
        return []

    lines = text.splitlines()
    # 行号必须与源码一一对应，所以只做「去引用前缀」而不删除行
    cleaned = [_QUOTE_RE.sub("", line.rstrip("\r")) for line in lines]
    headings: list[Heading] = []
    fence_char: str | None = None
    fence_len = 0
    in_comment = False

    # 跳过文档开头的 YAML frontmatter（规则与 markdown_render 一致）：
    # 匹配段覆盖「--- 开行 … 闭合行(含行尾换行或止于文末)」，数完整行数即可。
    fm_skip = 0
    fm = _FRONTMATTER_RE.match(text)
    if fm:
        head = text[: fm.end()]
        fm_skip = head.count("\n")
        if not head.endswith("\n"):
            fm_skip += 1  # 匹配止于闭合行行尾（文末无换行）

    for number, line in enumerate(cleaned, start=1):
        if number <= fm_skip:
            continue

        if in_comment:
            if "-->" in line:
                in_comment = False
            continue

        if fence_char is not None:
            match = _FENCE_RE.match(line)
            if match:
                marker, rest = match.group(1), match.group(2)
                # 关闭围栏：同字符、长度不短于开启、后面只能有空白
                if marker[0] == fence_char and len(marker) >= fence_len and not rest.strip():
                    fence_char = None
            continue

        match = _FENCE_RE.match(line)
        if match and match.group(1)[0] in "`~":
            fence_char = match.group(1)[0]
            fence_len = len(match.group(1))
            continue

        stripped = line.strip()
        if stripped.startswith("<!--"):
            if "-->" not in stripped[4:]:
                in_comment = True
            continue

        if not stripped:
            continue
        if _INDENT_CODE_RE.match(line):
            continue

        atx = _ATX_RE.match(line)
        if atx:
            level = len(atx.group(1))
            body = atx.group(2) or ""
            body = re.sub(r"[ \t]+#+[ \t]*$", "", body)
            body = body.strip()
            headings.append(
                Heading(
                    index=len(headings),
                    level=level,
                    text=plain_text(body) or "（无标题）",
                    line=number,
                )
            )
            continue

        setext = _SETEXT_RE.match(line)
        if setext:
            # Setext 的标题文字是上一行（且上一行必须是普通段落文本）
            previous = cleaned[number - 2].strip() if number >= 2 else ""
            if previous and not _is_block_start(previous) and not _SETEXT_RE.match(previous):
                level = 1 if setext.group(1).startswith("=") else 2
                headings.append(
                    Heading(
                        index=len(headings),
                        level=level,
                        text=plain_text(previous) or "（无标题）",
                        line=number - 1,
                    )
                )
                continue

    return headings


def _is_block_start(line: str) -> bool:
    """上一行是否是列表项/引用/标题等，不能作为 Setext 标题文字。"""
    if line.startswith(("- ", "* ", "+ ", "> ", "|")):
        return True
    if re.match(r"^\d+[.)]\s", line):
        return True
    return bool(_ATX_RE.match(line)) or bool(_FENCE_RE.match(line))


def parse_html_headings(text: str) -> list[Heading]:
    """解析 HTML 的 h1..h6 标题，顺序与 DOM 一致，供 HTML 预览大纲使用。

    跳过 script / style / 注释中的伪标签；`index` 与浏览器
    `document.querySelectorAll('h1,...,h6')` 的下标一一对应，`line` 为 1 基行号。
    """
    if not text:
        return []
    from html.parser import HTMLParser

    class _OutlineParser(HTMLParser):
        HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}

        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.headings: list[Heading] = []
            self._current: tuple[int, int, list[str]] | None = None
            self._skip = 0

        def _flush(self) -> None:
            if self._current is None:
                return
            level, line, chunks = self._current
            self._current = None
            label = " ".join("".join(chunks).split()) or "（无标题）"
            self.headings.append(
                Heading(index=len(self.headings), level=level, text=label, line=line)
            )

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style"):
                self._skip += 1
                return
            if self._skip:
                return
            if tag in self.HEADINGS:
                self._flush()
                self._current = (int(tag[1]), self.getpos()[0], [])

        def handle_endtag(self, tag):
            if tag in ("script", "style"):
                self._skip = max(0, self._skip - 1)
                return
            if self._skip:
                return
            if tag in self.HEADINGS and self._current is not None:
                if self._current[0] == int(tag[1]):
                    self._flush()

        def handle_data(self, data):
            if self._current is not None and not self._skip:
                self._current[2].append(data)

    parser = _OutlineParser()
    parser.feed(text)
    parser.close()
    parser._flush()
    return parser.headings


def outline_depth(headings: list[Heading]) -> int:
    """给 UI 用的层级跨度（最浅一级为 0）。"""
    if not headings:
        return 0
    return max(h.level for h in headings) - min(h.level for h in headings) + 1


@dataclass(frozen=True)
class OutlineNode:
    """带层级关系的标题节点，供大纲折叠使用。

    `key` 是从根到自身的 (level, text, 同名兄弟序号) 路径，编辑文档其它位置、
    行号变化时仍保持稳定；`depth` 为树深度（顶层 0）；`has_children` 表示
    后面是否有更深层的标题属于它。
    """

    heading: Heading
    key: tuple
    depth: int
    has_children: bool


def build_outline_nodes(headings: list[Heading]) -> list[OutlineNode]:
    """把扁平标题列表组织成可折叠的树节点（按出现顺序）。"""
    raw: list[tuple[Heading, tuple, int]] = []
    stack: list[tuple[int, tuple]] = []  # (level, path)
    ordinals: dict[tuple, int] = {}

    for heading in headings:
        while stack and stack[-1][0] >= heading.level:
            stack.pop()
        parent_path = stack[-1][1] if stack else ()
        sibling_key = (parent_path, heading.level, heading.text)
        ordinal = ordinals.get(sibling_key, 0)
        ordinals[sibling_key] = ordinal + 1
        path = parent_path + ((heading.level, heading.text, ordinal),)
        raw.append((heading, path, len(stack)))
        stack.append((heading.level, path))

    parent_paths = {path[:-1] for _, path, _ in raw}
    return [
        OutlineNode(
            heading=heading,
            key=path,
            depth=depth,
            has_children=path in parent_paths,
        )
        for heading, path, depth in raw
    ]


def visible_outline_nodes(nodes: list[OutlineNode], collapsed: set[tuple]) -> list[OutlineNode]:
    """按折叠集合过滤：任一祖先被折叠的后代标题不显示；被折叠节点自身仍显示。"""
    return [
        node for node in nodes
        if not any(node.key[:i] in collapsed for i in range(1, len(node.key)))
    ]


def collapse_all_keys(nodes: list[OutlineNode]) -> set[tuple]:
    """「全折」：把所有含子标题的节点标为折叠，只留顶层标题可见。"""
    return {node.key for node in nodes if node.has_children}


# 支持大纲的 format 全集（1.18.37 起含结构化代码/数据格式）
OUTLINE_FORMATS: frozenset[str] = frozenset(
    {"md", "html", "xml", "kml", "json", "py", "sh", "yaml", "toml", "ini"}
)


def headings_for(text: str, fmt: str) -> list[Heading]:
    """按 format 统一解析大纲标题；不支持的格式返回空列表。"""
    if fmt == "md":
        return parse_headings(text)
    if fmt == "html":
        return parse_html_headings(text)
    from . import structured_outline  # noqa: PLC0415

    return structured_outline.parse_structured_headings(text, fmt)
