"""Markdown 工具栏图标：Material Design Icons（MDI）标准素材注册。

图标**不再自绘**（1.18.29 用户拍板）：16×16 手绘 SVG 在真机渲染辨识度差
（标题 H+数字挤成一团、B/引用等字形变形），改用 Pictogrammers
Material Design Icons 7.4.47（Apache 2.0）的原始 24×24 SVG——
这是各类 Markdown 编辑器通用的工具栏图标集。

素材落盘于 ``data/icons/md/<mdi-name>.svg``（deb 安装到
/usr/share/gscratchpad/icons/md/，开发态回退源码树），本模块仅负责：

1. 按工具栏 kind → MDI 图标名的映射复制为 ``ink-md-<kind>-symbolic.svg``；
2. 注册到运行时图标搜索路径（symbolic/actions），由 GTK 按明暗主题
   自动重着色。

用法：构造窗口前调用 ``register()`` 一次，之后即可用
``Gtk.Image.new_from_icon_name("ink-md-bold-symbolic", ...)``。
"""

from __future__ import annotations

import atexit
import shutil
import tempfile
from pathlib import Path

from gi.repository import Gdk, Gtk

_DIR: Path | None = None
_REGISTERED = False

# kind（editor.MD_BUTTONS 的第二列）→ MDI 图标名（data/icons/md/<名>.svg）。
# undo / redo 不在此列，直接用 GTK 主题的 edit-undo/redo-symbolic。
_KIND_TO_MDI: dict[str, str] = {
    "h1": "format-header-1",
    "h2": "format-header-2",
    "h3": "format-header-3",
    "h4": "format-header-4",
    "h5": "format-header-5",
    "h6": "format-header-6",
    "bold": "format-bold",
    "italic": "format-italic",
    "highlight": "marker",
    "strike": "format-strikethrough",
    "quote": "format-quote-close",
    "code-block": "file-code-outline",
    "hr": "minus",
    "bullet": "format-list-bulleted",
    "number": "format-list-numbered",
    "todo": "checkbox-blank-outline",
    "todo-done": "checkbox-marked-outline",
    "link": "link",
    "image": "image-outline",
    "table": "table",
    "inline-code": "code-tags",
    "sup": "format-superscript",
    "sub": "format-subscript",
    "underline": "format-underline",
    "mermaid": "sitemap-outline",
    "math": "function",
    "callout": "information-outline",
}

# MDI 素材查找顺序：deb 安装目录 → 源码树（与 mode_icon_path 同模式）
_SRC_ROOT = Path(__file__).resolve().parent.parent.parent
_MDI_DIRS = (
    Path("/usr/share/gscratchpad/icons/md"),
    _SRC_ROOT / "data" / "icons" / "md",
)


def mdi_dir() -> Path:
    for d in _MDI_DIRS:
        if (d / "format-bold.svg").is_file():
            return d
    # 返回首选路径，调用方据此报错
    return _MDI_DIRS[0]


def register() -> None:
    """把 MDI 派生的 ink-md-* symbolic 图标加入搜索路径（幂等）。"""
    global _DIR, _REGISTERED
    if _REGISTERED:
        return
    display = Gdk.Display.get_default()
    if display is None:
        return
    src = mdi_dir()
    _DIR = Path(tempfile.mkdtemp(prefix="gscratchpad-mdicons-"))
    actions = _DIR / "symbolic" / "actions"
    actions.mkdir(parents=True)
    missing: list[str] = []
    for kind, mdi_name in _KIND_TO_MDI.items():
        src_file = src / f"{mdi_name}.svg"
        if not src_file.is_file():
            missing.append(mdi_name)
            continue
        # MDI SVG 逐字保留（24×24、单 path，重着色语义交由 GTK symbolic
        # 机制），仅按工具栏命名约定改名。
        shutil.copyfile(src_file, actions / f"ink-md-{kind}-symbolic.svg")
    if missing:
        raise FileNotFoundError(
            f"MDI 图标素材缺失（{src}）: {', '.join(missing)}"
        )
    # GTK4 的 add_search_path 直接接受图标所在目录（如 .../symbolic/actions）
    Gtk.IconTheme.get_for_display(display).add_search_path(str(actions))
    _REGISTERED = True
    atexit.register(_cleanup)


def _cleanup() -> None:
    if _DIR is not None:
        shutil.rmtree(_DIR, ignore_errors=True)
