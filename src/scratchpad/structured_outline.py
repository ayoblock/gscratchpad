"""结构化文档大纲解析（纯逻辑，无 GI 依赖）。

按用户拍板的节点语义，为代码与数据格式产出与源码行严格对应的 Heading 表：

- XML    ：元素嵌套树，标签名作节点，层级 = 嵌套深度
- KML    ：优先取 <name> 文本代表其父元素，无 <name> 时回退标签名；跳过根 <kml>
- JSON   ：对象键路径（如 features、properties.name、[0].name），层级 = 容器深度
- Py     ：class / def 定义，层级 = 缩进层级（方法归到类下）
- Sh     ：function name() / name() {}，扁平
- YAML   ：顶层/缩进键，层级 = 缩进层级
- TOML   ：[section] 与键（section 下键层级 +1）
- INI    ：[section] 与键（section 下键层级 +1）

Heading.line 为 1 基源码行号，供大纲点击跳转；level 为 1 基层级，供树折叠。
分屏滚动同步的锚点插值仍只用于 md/html（其 DOM 有 h1..h6），本模块不参与。
"""

from __future__ import annotations

import re
from xml.parsers import expat

from .outline import Heading

# 支持结构化大纲的 format（不含 md/html，二者由 outline.py 各自解析）
STRUCTURED_FORMATS: frozenset[str] = frozenset(
    {"xml", "kml", "json", "py", "sh", "yaml", "toml", "ini"}
)

# KML 中可作大纲节点的容器元素（其它如 description / Point / coordinates 为元数据，跳过）
_KML_CONTAINERS: frozenset[str] = frozenset({
    "document", "folder", "placemark", "networklink", "networklinkcontrol",
    "groundoverlay", "photooverlay", "screenoverlay", "tour",
})


def parse_structured_headings(text: str, fmt: str) -> list[Heading]:
    """按 format 解析结构化大纲；不支持的格式返回空列表。"""
    if not text or fmt not in STRUCTURED_FORMATS:
        return []
    parser = _PARSERS.get(fmt)
    return parser(text) if parser is not None else []


# ------------------------------------------------------------------ XML / KML


def _parse_xml(text: str, *, kml: bool) -> list[Heading]:
    headings: list[Heading] = []
    stack: list[dict] = []

    def start(name: str, _attrs) -> None:
        line = parser.CurrentLineNumber
        tag = name.rsplit(":", 1)[-1]
        depth = len(stack) + 1
        entry = {
            "tag": tag, "depth": depth, "line": line,
            "chunks": [], "name_line": None, "emitted": False,
        }
        stack.append(entry)
        if not kml and not (depth == 1 and tag == "kml"):
            headings.append(Heading(len(headings), depth, tag, line))
            entry["emitted"] = True

    def char(data: str) -> None:
        if stack and stack[-1]["tag"] == "name":
            entry = stack[-1]
            entry["chunks"].append(data)
            if entry["name_line"] is None:
                entry["name_line"] = parser.CurrentLineNumber

    def end(_name: str) -> None:
        entry = stack.pop() if stack else None
        if entry is None or not kml:
            return
        if entry["tag"] == "name":
            if stack:
                parent = stack[-1]
                label = "".join(entry["chunks"]).strip()
                level = max(1, parent["depth"] - 1)  # 跳过根 <kml>，层级从 1 起
                if label:
                    headings.append(
                        Heading(len(headings), level, label,
                                entry["name_line"] or entry["line"])
                    )
                else:
                    headings.append(
                        Heading(len(headings), level, parent["tag"], parent["line"])
                    )
                parent["emitted"] = True
        elif not entry["emitted"] and entry["tag"].lower() in _KML_CONTAINERS:
            headings.append(
                Heading(len(headings), entry["depth"] - 1, entry["tag"], entry["line"])
            )

    parser = expat.ParserCreate()
    parser.buffer_text = True
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = char
    try:
        parser.Parse(text, True)
    except expat.ExpatError:
        return _parse_xml_regex(text, kml=kml)
    return headings


_TAG_RE = re.compile(r"<(/?)([A-Za-z_][\w:.-]*)")


def _parse_xml_regex(text: str, *, kml: bool) -> list[Heading]:
    """XML  malformed（如截断）时的行级回退：按标签嵌套栈产出节点。"""
    headings: list[Heading] = []
    stack: list[tuple[str, int, int, str]] = []  # (tag, depth, line, name_chunks)
    for lineno, line in enumerate(text.splitlines(), start=1):
        for closing, tag in _TAG_RE.findall(line):
            short = tag.rsplit(":", 1)[-1]
            if closing:
                if stack and stack[-1][0] == short:
                    entry = stack.pop()
                    if kml and entry[3].strip():
                        headings.append(
                            Heading(len(headings), entry[1], entry[3].strip(), entry[2])
                        )
                    elif kml and entry[0].lower() in _KML_CONTAINERS:
                        headings.append(
                            Heading(len(headings), entry[1] - 1, entry[0], entry[2])
                        )
            else:
                depth = len(stack) + 1
                stack.append((short, depth, lineno, ""))
                if not kml and not (depth == 1 and short == "kml"):
                    headings.append(Heading(len(headings), depth, short, lineno))
    return headings


# ------------------------------------------------------------------ JSON


def _parse_json(text: str) -> list[Heading]:
    """扫描 JSON 字面量，记录对象键路径与 1 基行号（不做完整语法校验）。"""
    headings: list[Heading] = []
    stack: list[dict] = []  # {"kind", "path", "count", "pending_key"}
    n = len(text)
    i = 0

    def line_of(pos: int) -> int:
        return text.count("\n", 0, pos) + 1

    def parent_path() -> str:
        return stack[-1]["path"] if stack else ""

    def skip_ws(pos: int) -> int:
        while pos < n and text[pos] in " \t\r\n":
            pos += 1
        return pos

    while i < n:
        c = text[i]
        if c in " \t\r\n,:":
            i += 1
            continue
        if c == "{":
            path = ""
            if stack:
                top = stack[-1]
                if top["kind"] == "obj":
                    key = top["pending_key"]
                    top["pending_key"] = None
                    if key:
                        path = f"{top['path']}.{key}" if top["path"] else key
                else:
                    top["count"] += 1
                    path = f"{top['path']}[{top['count'] - 1}]"
            stack.append({"kind": "obj", "path": path, "count": 0, "pending_key": None})
            i += 1
            continue
        if c == "[":
            path = ""
            if stack:
                top = stack[-1]
                if top["kind"] == "obj":
                    key = top["pending_key"]
                    top["pending_key"] = None
                    if key:
                        path = f"{top['path']}.{key}" if top["path"] else key
                else:
                    top["count"] += 1
                    path = f"{top['path']}[{top['count'] - 1}]"
            stack.append({"kind": "arr", "path": path, "count": 0, "pending_key": None})
            i += 1
            continue
        if c in "}]":
            if stack:
                stack.pop()
            i += 1
            continue
        if c == '"':
            start = i
            i += 1
            buf: list[str] = []
            while i < n:
                ch = text[i]
                if ch == "\\" and i + 1 < n:
                    buf.append(text[i + 1])
                    i += 2
                    continue
                if ch == '"':
                    i += 1
                    break
                buf.append(ch)
                i += 1
            key = "".join(buf)
            # 栈顶为对象且字符串后紧跟 ':' → 这是对象键
            after = skip_ws(i)
            if stack and stack[-1]["kind"] == "obj" and text[after:after + 1] == ":":
                path = f"{parent_path()}.{key}" if parent_path() else key
                stack[-1]["pending_key"] = key
                headings.append(Heading(len(headings), len(stack), path, line_of(start)))
            continue
        i += 1  # 数字 / true / false / null
    return headings


# ------------------------------------------------------------------ Python / Shell


_PY_DEF_RE = re.compile(r"^(\s*)(class|def)\s+([A-Za-z_]\w*)\b")
_SH_FUNC_RE = re.compile(r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\s*\)\s*(\{|$)")


def _parse_py(text: str) -> list[Heading]:
    headings: list[Heading] = []
    indents: list[int] = []
    in_triple: str | None = None
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if in_triple:
            if in_triple in stripped:
                in_triple = None
            continue
        if stripped.startswith("#"):
            continue
        if '"""' in stripped or "'''" in stripped:
            quote = '"""' if '"""' in stripped else "'''"
            if stripped.count(quote) % 2 == 1:
                in_triple = quote
            continue
        match = _PY_DEF_RE.match(line)
        if match:
            indent = len(match.group(1).expandtabs(4))
            while indents and indent <= indents[-1]:
                indents.pop()
            indents.append(indent)
            headings.append(
                Heading(len(headings), len(indents),
                        f"{match.group(2)} {match.group(3)}", lineno)
            )
    return headings


def _parse_sh(text: str) -> list[Heading]:
    headings: list[Heading] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith("#"):
            continue
        match = _SH_FUNC_RE.match(line)
        if match:
            headings.append(
                Heading(len(headings), 1, f"{match.group(1)}()", lineno)
            )
    return headings


# ------------------------------------------------------------------ YAML / TOML / INI


_YAML_KEY_RE = re.compile(r"^([ \t]*)([A-Za-z_][\w.-]*)\s*:(?=\s|$)")
_TOML_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(?:#.*)?$")
_TOML_KEY_RE = re.compile(r"^([A-Za-z_][\w.-]*)\s*=")
_INI_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_INI_KEY_RE = re.compile(r"^([^=;:#\s][^=]*?)\s*=")


def _parse_yaml(text: str) -> list[Heading]:
    headings: list[Heading] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "-", "---", "...")):
            continue
        match = _YAML_KEY_RE.match(line)
        if match:
            indent = len(match.group(1).expandtabs(2))
            level = min(5, 1 + indent // 2)
            headings.append(Heading(len(headings), level, match.group(2), lineno))
    return headings


def _parse_toml(text: str) -> list[Heading]:
    headings: list[Heading] = []
    in_section = False
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        sec = _TOML_SECTION_RE.match(line)
        if sec:
            in_section = True
            headings.append(Heading(len(headings), 1, sec.group(1).strip(), lineno))
            continue
        key = _TOML_KEY_RE.match(line)
        if key:
            headings.append(
                Heading(len(headings), 2 if in_section else 1, key.group(1), lineno)
            )
    return headings


def _parse_ini(text: str) -> list[Heading]:
    headings: list[Heading] = []
    in_section = False
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        sec = _INI_SECTION_RE.match(line)
        if sec:
            in_section = True
            headings.append(Heading(len(headings), 1, sec.group(1).strip(), lineno))
            continue
        key = _INI_KEY_RE.match(line)
        if key:
            headings.append(
                Heading(len(headings), 2 if in_section else 1, key.group(1).strip(), lineno)
            )
    return headings


_PARSERS = {
    "xml": lambda text: _parse_xml(text, kml=False),
    "kml": lambda text: _parse_xml(text, kml=True),
    "json": _parse_json,
    "py": _parse_py,
    "sh": _parse_sh,
    "yaml": _parse_yaml,
    "toml": _parse_toml,
    "ini": _parse_ini,
}
