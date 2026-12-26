"""文档格式注册表（单一事实来源，纯逻辑无 GI 依赖）。

集中定义支持的 format 及其元数据，供 store（CHECK 约束 / 镜像文件清理）、
window（格式菜单 / 打开过滤器 / 打开时判定）、editor（GtkSource 高亮）、
preview（Pygments 高亮）、sidebar（分组与磁盘树）、fssearch（目录搜索）共享，
避免多处硬编码不同步。

format 值同时用作数据库 documents.format 与镜像文件名 {doc_id}.{fmt} 的
扩展名，因此保持简短、无点、稳定的标识符。
"""

from __future__ import annotations

from pathlib import Path

# format -> (显示名, 图标名, GtkSource lang_id, Pygments lexer 别名或 None)
# - lang_id 为空表示源码视图不高亮；lexer 为 None 表示预览按纯文本 <pre> 呈现
# - html 预览原文载入（不走 Pygments）；kml 单列 format，但高亮复用 xml lexer
FORMAT_META: dict[str, tuple[str, str, str, str | None]] = {
    "txt":  ("纯文本 TXT", "text-x-generic-symbolic", "", None),
    "md":   ("Markdown", "text-markdown-symbolic", "markdown", None),
    "html": ("网页 HTML", "text-html-symbolic", "html", None),
    "xml":  ("XML", "text-x-generic-symbolic", "xml", "xml"),
    "kml":  ("KML", "text-x-generic-symbolic", "xml", "xml"),
    "json": ("JSON", "text-x-generic-symbolic", "json", "json"),
    "py":   ("Python", "auditable-code-symbolic", "python", "python"),
    "sh":   ("Shell", "auditable-code-symbolic", "sh", "bash"),
    "css":  ("CSS", "auditable-code-symbolic", "css", "css"),
    "js":   ("JavaScript", "auditable-code-symbolic", "js", "javascript"),
    "ts":   ("TypeScript", "auditable-code-symbolic", "typescript", "typescript"),
    "yaml": ("YAML", "text-x-generic-symbolic", "yaml", "yaml"),
    "toml": ("TOML", "text-x-generic-symbolic", "toml", "toml"),
    "c":    ("C", "auditable-code-symbolic", "c", "c"),
    "cpp":  ("C++", "auditable-code-symbolic", "cpp", "cpp"),
    "rs":   ("Rust", "auditable-code-symbolic", "rust", "rust"),
    "go":   ("Go", "auditable-code-symbolic", "go", "go"),
    "java": ("Java", "auditable-code-symbolic", "java", "java"),
    "sql":  ("SQL", "auditable-code-symbolic", "sql", "sql"),
    "ini":  ("INI", "text-x-generic-symbolic", "ini", "ini"),
    "csv":  ("CSV", "text-x-generic-symbolic", "csv", None),
    "tex":  ("LaTeX", "text-x-generic-symbolic", "latex", "latex"),
}

FORMAT_ORDER: tuple[str, ...] = tuple(FORMAT_META)
FORMAT_NAMES: dict[str, str] = {k: v[0] for k, v in FORMAT_META.items()}
FORMAT_ICONS: dict[str, str] = {k: v[1] for k, v in FORMAT_META.items()}
FORMAT_LANGS: dict[str, str] = {k: v[2] for k, v in FORMAT_META.items()}
FORMAT_LEXERS: dict[str, str | None] = {k: v[3] for k, v in FORMAT_META.items()}

# 扩展名 → format（含别名）。未列出的扩展名一律归 txt。
EXT_TO_FORMAT: dict[str, str] = {
    ".txt": "txt", ".text": "txt", ".log": "txt",
    ".md": "md", ".markdown": "md", ".mkd": "md",
    ".html": "html", ".htm": "html",
    ".xml": "xml", ".svg": "xml", ".plist": "xml",
    ".kml": "kml",
    ".json": "json",
    ".py": "py", ".pyw": "py",
    ".sh": "sh", ".bash": "sh", ".zsh": "sh",
    ".css": "css",
    ".js": "js",
    ".ts": "ts",
    ".yaml": "yaml", ".yml": "yaml",
    ".toml": "toml",
    ".c": "c", ".h": "c",
    ".cpp": "cpp",
    ".rs": "rs",
    ".go": "go",
    ".java": "java",
    ".sql": "sql",
    ".ini": "ini", ".cfg": "ini", ".conf": "ini",
    ".csv": "csv", ".tsv": "csv",
    ".tex": "tex",
    # 无专用高亮的常见文本后缀，归 txt
    ".rst": "txt", ".org": "txt", ".bib": "txt",
}

# 其它会被当作文本打开/拖放/搜索的后缀（供 TEXT_EXTS 使用）
EXTRA_TEXT_EXTS: frozenset[str] = frozenset({".rst", ".org", ".bib"})

# format → 主扩展名集合（反向生成，供镜像清理与过滤器）
FORMAT_EXTS: dict[str, frozenset[str]] = {
    fmt: frozenset(ext for ext, f in EXT_TO_FORMAT.items() if f == fmt)
    for fmt in FORMAT_ORDER
}

# 所有可识别的文本后缀（含驱动器白名单外的别名）
TEXT_EXTS: frozenset[str] = frozenset(EXT_TO_FORMAT) | EXTRA_TEXT_EXTS

# SQLite CHECK 约束片段（字符串字面量均为纯字母，安全）
FORMAT_CHECK_SQL = "format IN (" + ", ".join(f"'{fmt}'" for fmt in FORMAT_ORDER) + ")"


def fmt_for_path(path: str | Path) -> str:
    """按文件扩展名判定 format；未知扩展名归 txt。"""
    return EXT_TO_FORMAT.get(Path(path).suffix.lower(), "txt")


def lang_for_format(fmt: str) -> str:
    """format 对应的 GtkSource 语言 id（空串表示不高亮）。"""
    return FORMAT_LANGS.get(fmt, "")


def lexer_for_format(fmt: str) -> str | None:
    """format 对应的 Pygments lexer 别名（None 表示预览按纯文本）。"""
    return FORMAT_LEXERS.get(fmt)


def label_for_format(fmt: str) -> str:
    return FORMAT_NAMES.get(fmt, fmt.upper())


# 格式菜单分组（每个 section 一个标题，条目按序）
FORMAT_MENU_SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("文档", ("txt", "md", "html")),
    ("标记与数据", ("xml", "kml", "json", "yaml", "toml", "ini", "csv")),
    ("编程与脚本", ("py", "sh", "js", "ts", "css", "c", "cpp", "rs", "go", "java", "sql", "tex")),
)
