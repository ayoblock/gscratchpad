"""主窗口：多标签管理、自动保存调度、模式切换、状态栏。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
gi.require_version("WebKit", "6.0")
gi.require_version("GdkPixbuf", "2.0")

from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

from . import annotations as ann_mod  # noqa: E402
from . import assets, doc_encoding, formats, keymap, lineops, mdicons, paths, snippets  # noqa: E402
from .dav_config import SyncManager  # noqa: E402
from .dav_dialog import SyncDialog  # noqa: E402
from .command_menu import (
    DEFAULT_COLLAPSED,
    Command,
    CommandMenu,
    CommandSection,
    format_accel,  # noqa: E402
)
from .editor import MODE_PREVIEW, MODE_SOURCE, MODE_SPLIT, EditorPage  # noqa: E402
from .clipboard import set_clipboard_utf8  # noqa: E402
from .settings_dialog import (  # noqa: E402
    ChoiceSetting, SettingsColumn, SettingsDialog, SettingsLink, ToggleSetting,
)

# 设置宽度循环顺序：关闭 → 85% → 75% → 50% → 关闭（Ctrl+Shift+M）
# （内部标识沿用 writing_* 命名与 meta key，避免偏好迁移；源码/预览两区同时生效）
WRITING_CYCLE = ("off", "85", "75", "50")
# 打字机模式光标行位置候选（视口百分比，50=居中，33≈SoloMD 的 1/3 处）
TYPEWRITER_ALIGNS = ("25", "33", "50", "66", "75")
from .outline import (  # noqa: E402
    OUTLINE_FORMATS, build_outline_nodes, collapse_all_keys, headings_for, plain_text,
)
from .sidebar import Sidebar  # noqa: E402
from .store import Document, SaveState, Store  # noqa: E402

# 左上角分屏 / 预览模式按钮使用用户指定的 PNG 图标（纯黑 alpha 蒙版），
# 按主题重着色：浅色黑 / 深色白，避免深色主题下纯黑图标不可见。
_MODE_ICON_FILES = {
    MODE_SPLIT: "mode-split",
    MODE_PREVIEW: "mode-preview",
}
_MODE_ICON_SIZE = 18


def _mode_icon_texture(name: str, dark: bool) -> Gdk.Texture | None:
    """把自定义 PNG 的 alpha 蒙版按当前主题重着色为 18×18 纹理。"""
    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(paths.mode_icon_path(name)))
    except GLib.Error:
        return None
    size = _MODE_ICON_SIZE
    scaled = pixbuf.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR)
    stride = scaled.get_rowstride()
    channels = scaled.get_n_channels()
    rgb = (255, 255, 255) if dark else (0, 0, 0)
    pixels = bytearray(scaled.get_pixels())
    for row in range(size):
        base = row * stride
        for col in range(size):
            off = base + col * channels
            pixels[off:off + 3] = bytes(rgb)
    out = GdkPixbuf.Pixbuf.new_from_bytes(
        GLib.Bytes.new(bytes(pixels)),
        GdkPixbuf.Colorspace.RGB,
        True,
        8,
        size,
        size,
        stride,
    )
    ok, png = out.save_to_bufferv("png", [], [])
    if not ok:
        return None
    return Gdk.Texture.new_from_bytes(GLib.Bytes.new(png))


AUTOSAVE_DELAY_MS = 300
_KEYDEBUG = bool(os.environ.get("GSCRATCHPAD_KEYDEBUG"))
FORMAT_ICON = formats.FORMAT_ICONS

IMAGE_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".tiff", ".avif",
}
MD_EXTS = frozenset(formats.FORMAT_EXTS["md"])
HTML_EXTS = frozenset(formats.FORMAT_EXTS["html"])
TEXT_EXTS = formats.TEXT_EXTS

# 快捷键说明对话框的内容：(分组名, ((加速键, 说明), …))；加速键为空表示只列说明
SHORTCUTS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "标签页",
        (
            ("<Control>N", "新建标签"),
            ("<Control>O", "打开本机文件（可多选）"),
            ("<Control>S", "保存到本机文件（未关联时另存为）"),
            ("<Control>W", "关闭当前标签（保留文档）"),
            ("<Control>Tab", "下一个标签"),
            ("<Control><Shift>Tab", "上一个标签"),
            ("", "Ctrl+1 … Ctrl+9：切换到指定标签"),
        ),
    ),
    (
        "编辑",
        (
            ("<Control>Z", "撤销"),
            ("<Control><Shift>Z", "重做"),
            ("<Control>F", "查找"),
            ("<Control>H", "替换"),
            ("<Control><Shift>F", "在目录中搜索"),
            ("<Control><Shift>H", "目录批量替换"),
            ("<Control><Shift>P", "切换源码 / 预览"),
            ("<Control><Shift>M", "设置宽度：关闭 → 85% → 75% → 50% 循环"),
            ("<Control><Shift>T", "打字机模式：光标行固定于视口百分比处（开 / 关）"),
            ("<Control><Shift>I", "格式化排版（JSON / XML / HTML / Python / Bash）"),
            ("<Control>B", "Markdown 加粗（编辑区右下角悬浮键可开工具条）"),
            ("<Control>I", "Markdown 斜体"),
            ("", "行操作：菜单「行操作」（重复 / 删除 / 上移 / 下移 / 分割 / 合并 / 排序等）"),
            ("", "自动换行：状态栏「换行」开关（开 = 词边界折行 + 长串强制折行，关 = 不换行）"),
            ("<Control>K", "命令菜单（菜单 + 命令搜索）"),
            ("<Control>comma", "设置弹框（横版集中管理偏好，可搜索具体设置项）"),
            ("<Control><Shift>E", "片段与自动补全设置"),
            ("F9", "显示 / 隐藏侧边栏"),
            ("F11", "全屏模式（进入 / 退出）"),
            ("<Control><Alt>B", "无边框模式（隐藏 / 显示 GTK 框体）"),
            ("", "输入触发词后按 Tab 展开片段（Bash / Markdown / HTML 等）"),
            ("", "自定义片段快捷键在「片段与自动补全」里录制"),
            ("", "简体 ↔ 繁体（菜单「工具」，需系统安装 opencc）"),
        ),
    ),
)


def _human_size(size: float) -> str:
    """字节数 → 便于阅读的字符串（B/KB/MB/GB，一位小数）。"""
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _read_text_file(path: Path) -> tuple[str, "doc_encoding.DocEncoding"]:
    """读取文本文件并探测编码/BOM/换行符；含 NUL 视为二进制。

    返回 (LF 归一化文本, DocEncoding)，供打开/重载时继承原文件编码属性。
    UTF-16 LE/BE 含 NUL 字节，按 BOM 识别后放行，不误判为二进制。
    """
    from . import doc_encoding

    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return doc_encoding.decode(data)
    if b"\x00" in data[:4096]:
        raise ValueError("二进制文件，不支持作为文本打开")
    return doc_encoding.decode(data)


class ScratchpadWindow(Adw.ApplicationWindow):
    def __init__(self, application: Adw.Application, store: Store) -> None:
        super().__init__(application=application)
        self.store = store
        self.set_title(paths.APP_NAME)
        self.set_default_size(1000, 700)
        # 全局默认打开模式（1.18.50）：新建 / 打开文档时的初始视图，跨重启持久化，
        # 改动即对所有已打开标签与后续新文档生效（全局优先于每文档旧记忆）。
        self._default_open_mode = self.store.get_meta("default_open_mode", MODE_SOURCE) or MODE_SOURCE
        if self._default_open_mode not in (MODE_SOURCE, MODE_SPLIT, MODE_PREVIEW):
            self._default_open_mode = MODE_SOURCE
        self.mode = self._default_open_mode
        # 写作模式：'off' 或 '50' / '75' / '85'（启动时从 meta 恢复）
        self._writing_mode = "off"
        self._writing_action: Gio.SimpleAction | None = None
        self._timers: dict[str, int] = {}
        self._pages: dict[str, EditorPage] = {}
        # 关联文件的「载入时磁盘基线」：判定重载是否需要确认（见 _reload_page_file）
        self._disk_baselines: dict[str, str] = {}
        self._closing = False
        self._file_save_banner_until = 0.0
        self._sidebar_timer: int | None = None
        self._suppress_sidebar_persist = False
        # 侧栏停靠位移动画（1.18.10）：tick 回调 id + 当前动画目标宽度。
        # 快速反复开关时旧动画先停，再以最新目标启动，避免两段动画抢 position。
        self._dock_tick_id: int | None = None
        self._dock_target = 310
        self._dock_animating = False  # 动画期的 position 变化不当成用户拖拽
        self._dock_token = 0  # 动画代次：递增即让旧回调自然退出
        self._sidebar_shown = False  # 逻辑显隐（动画期间也立即反映目标态）
        self._outline_timer: int | None = None
        self._outline_sig: tuple | None = None
        self._suppress_outline_persist = False
        self._suppress_outline_activate = False
        # 大纲折叠状态按标签独立，存放在 EditorPage._outline_collapsed；
        # 此处以属性代理当前标签，_fallback_collapsed 供无标签时使用。
        self._fallback_collapsed: set[tuple] = set()
        self._outline_headings: list = []
        self._outline_fmt = "md"
        # 页内大纲栏宽度全局统一（可拖拽，持久化到 meta）
        try:
            self._outline_width = max(
                160, min(520, int(self.store.get_meta("inline_outline_width") or "240"))
            )
        except ValueError:
            self._outline_width = 240
        self._closed_docs: list = []
        self._folder_dialog = None  # 目录搜索/替换对话框（防 GC）
        self._compare_window = None  # 独立文档对比窗口（防 GC）
        self._versions_dialog = None  # 版本历史弹框（防 GC）
        self._pipe_dialog = None  # 管道外部命令弹框（防 GC）
        self._goto_dialog = None  # Goto Anything 弹框（防 GC）
        self._goto_line_dialog = None  # 跳转到行弹框（防 GC）
        self._settings_dialog = None  # 独立设置弹框（防 GC）
        self._panel_tab = self.store.get_meta("inline_panel_tab", "outline")
        if self._panel_tab not in ("outline", "annotations"):
            self._panel_tab = "outline"
        self.snippets: list[snippets.Snippet] = []
        self._snippet_actions: list[str] = []
        self._snippets_dialog = None
        self._snippet_editor = None
        # WebDAV 云同步（对齐 zibsolk：本地一层目录 ↔ WebDAV root，手动触发）
        self.cloud = SyncManager(self.store)
        self.cloud.on_status = self._on_cloud_status
        from . import dav_direct

        self.remote_registry = dav_direct.RemoteRegistry(self.store)
        from .sftp_direct import SftpRegistry

        self.sftp_registry = SftpRegistry(self.store)
        from .remote_links import RemoteLinkStore

        self.remote_links = RemoteLinkStore(self.store)
        self._dav_open_dialog = None
        self._dav_conflict_dialog = None
        self._sftp_config_dialog = None
        self._remote_connect_dialog = None  # 统一「打开远程文件」连接弹框（防 GC）

        style = Adw.StyleManager.get_default()
        style.connect("notify::dark", self._on_theme_changed)

        self._build_ui()
        self._build_actions()
        self._init_snippets()
        self._apply_color_scheme(self.store.get_meta("color_scheme", "default"), persist=False)
        # Markdown 第二行工具栏开关状态（默认关闭；set_active 触发
        # toggled 回调完成显隐与回写）
        self.md_toggle.set_active(
            self.store.get_meta("md_toolbar_visible", "0") == "1"
        )
        self._restore_geometry()
        # 无边框模式启动回放（借鉴 Kmlens/ubuntu：持久化 + 开机应用）
        self._header.set_visible(not self._borderless())

        # Ctrl+F / Ctrl+H 三重保险：
        # 1) 窗口 capture 阶段直接调 show_search，不经过 action muxer；
        # 2) 窗口级 ShortcutController（GLOBAL），与 accel 同源但独立于焦点控件；
        # 3) 标题栏放大镜按钮 + 菜单项，鼠标也能到达同一功能。
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_ctrl.connect("key-pressed", self._on_window_key)
        self.add_controller(key_ctrl)

        sc = Gtk.ShortcutController()
        sc.set_scope(Gtk.ShortcutScope.GLOBAL)
        sc.add_shortcut(
            Gtk.Shortcut(
                trigger=Gtk.ShortcutTrigger.parse_string("<Control>f"),
                action=Gtk.NamedAction.new("win.find"),
            )
        )
        sc.add_shortcut(
            Gtk.Shortcut(
                trigger=Gtk.ShortcutTrigger.parse_string("<Control>h"),
                action=Gtk.NamedAction.new("win.replace"),
            )
        )
        sc.add_shortcut(
            Gtk.Shortcut(
                trigger=Gtk.ShortcutTrigger.parse_string("<Control><Shift>f"),
                action=Gtk.NamedAction.new("win.fs-search"),
            )
        )
        sc.add_shortcut(
            Gtk.Shortcut(
                trigger=Gtk.ShortcutTrigger.parse_string("<Control><Shift>h"),
                action=Gtk.NamedAction.new("win.fs-replace"),
            )
        )
        sc.add_shortcut(
            Gtk.Shortcut(
                trigger=Gtk.ShortcutTrigger.parse_string("<Control>k"),
                action=Gtk.NamedAction.new("win.command-menu"),
            )
        )
        self.add_controller(sc)

        self.store.on_save_state(self._on_save_state)

        self.connect("close-request", self._on_close_request)

    def _on_window_key(self, _ctrl, keyval, _code, state) -> bool:
        if _KEYDEBUG:
            print(f"[keys] keyval={keyval:#x} state={int(state):#x}", file=sys.stderr, flush=True)
        if keyval == Gdk.KEY_Escape and not (
            state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK)
        ):
            # 查找栏打开时 Esc 归 SearchBar（先关查找再谈侧栏），避免抢走它的关闭
            page = self._current_page()
            if page is not None and page.search_bar.get_search_mode():
                return False
            if self.sidebar_visible():
                self.hide_sidebar()
                return True
            if self.outline_visible():
                self.hide_outline()
                return True
            return False
        if not state & Gdk.ModifierType.CONTROL_MASK:
            return False
        if state & (Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.ALT_MASK):
            return False
        if keyval in (Gdk.KEY_c, Gdk.KEY_C):
            # Ctrl+C：窗口 CAPTURE 阶段抢在 GtkTextView 内置 text.copy-clipboard
            # 之前，改走显式 UTF8_STRING，避免中文被消费方按 Latin-1 转成 \\XX。
            # 仅拦截「焦点在编辑器且有选区」；无选区或焦点在搜索框等处交还内置行为。
            page = self._current_page()
            if page is not None and page.view.has_focus() and page.buffer.get_has_selection():
                page.copy_as_utf8_text()
                return True
            return False
        if keyval in (Gdk.KEY_f, Gdk.KEY_F):
            page = self._current_page()
            if page is not None:
                page.show_search(False)
                return True
        elif keyval in (Gdk.KEY_h, Gdk.KEY_H):
            page = self._current_page()
            if page is not None:
                page.show_search(True)
                return True
        return False

    # ================================================================== UI 构建

    def _build_ui(self) -> None:
        # 1.18.42：弹框式 Adw.ToastOverlay 已移除，提示消息走底部状态栏
        # （show_status / _status_msg）。
        # 外原生式布局（1.18.12）：Paned 提升为窗口根容器，侧栏为 start child
        # 占满窗口全高；顶栏 / Markdown 工具栏 / 正文 / 状态栏组成内容列作为
        # end child，侧栏开合时它们随内容区一起被挤压（区别于 1.18.9-1.18.11
        # 只挤压 tabbar+tabview 的内停靠形态）。
        self.dock = Gtk.Paned(
            orientation=Gtk.Orientation.HORIZONTAL, css_classes=["dock-paned"]
        )
        self.set_content(self.dock)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        header = Adw.HeaderBar()
        header.add_css_class("gs-header")
        title = Adw.WindowTitle(title=paths.APP_NAME, subtitle="")
        header.set_title_widget(title)
        self._header = header

        # 编辑模式切换（三态按钮组）
        self.mode_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=0, css_classes=["linked"]
        )
        self._mode_buttons: dict[str, Gtk.ToggleButton] = {}
        self._mode_icons: dict[str, Gtk.Image] = {}
        dark = Adw.StyleManager.get_default().get_dark()
        for mode, icon, tooltip in (
            (MODE_SOURCE, "document-edit-symbolic", "源码编辑"),
            (MODE_SPLIT, "view-dual-symbolic", "分屏预览"),
            (MODE_PREVIEW, "view-reveal-symbolic", "实时预览"),
        ):
            if mode in _MODE_ICON_FILES:
                image = Gtk.Image()
                texture = _mode_icon_texture(_MODE_ICON_FILES[mode], dark)
                if texture is not None:
                    image.set_from_paintable(texture)
                btn = Gtk.ToggleButton(
                    child=image, tooltip_text=tooltip, active=(mode == self._default_open_mode)
                )
                self._mode_icons[mode] = image
            else:
                btn = Gtk.ToggleButton(
                    icon_name=icon, tooltip_text=tooltip, active=(mode == self._default_open_mode)
                )
            btn.set_css_classes(["md-header-btn"])
            btn.connect("toggled", self._on_mode_toggled, mode)
            self.mode_box.append(btn)
            self._mode_buttons[mode] = btn

        # 写作宽度 + 打字机模式合并为单一入口（1.18.14）：图标沿用打字机模式的
        # input-keyboard-symbolic；所有百分比选项全部平铺在一级菜单（无子菜单），
        # 用带标题的分组区分「打字机模式」「光标行位置」「设置宽度」。
        self.typewriter_button = Gtk.MenuButton(
            icon_name="input-keyboard-symbolic",
            tooltip_text="打字机模式与设置宽度（Ctrl+Shift+T 切跟随，Ctrl+Shift+M 切宽度）",
        )
        self.typewriter_button.set_css_classes(["md-header-btn"])
        tw_menu = Gio.Menu()
        tw_section = Gio.Menu()
        tw_section.append("跟随滚动（光标行固定）", "win.typewriter-mode")
        tw_section.append("遮罩其它行", "win.paragraph-dim")
        tw_menu.append_section("打字机模式", tw_section)

        align_section = Gio.Menu()
        for label, value in (
            ("视口 25%（偏上）", "25"),
            ("视口 33%（约 1/3 处）", "33"),
            ("视口 50%（居中）", "50"),
            ("视口 66%", "66"),
            ("视口 75%（偏下）", "75"),
        ):
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value(
                "win.typewriter-align", GLib.Variant.new_string(value)
            )
            align_section.append_item(item)
        tw_menu.append_section("光标行位置（视口百分比）", align_section)

        width_section = Gio.Menu()
        for label, value in (
            ("关闭（满宽）", "off"),
            ("居中 85%", "85"),
            ("居中 75%", "75"),
            ("居中 50%", "50"),
        ):
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value(
                "win.writing-mode", GLib.Variant.new_string(value)
            )
            width_section.append_item(item)
        tw_menu.append_section("设置宽度（页面百分比）", width_section)

        self.typewriter_button.set_menu_model(tw_menu)
        self.mode_box.append(self.typewriter_button)

        # 侧边栏开关与三态模式按钮放在一起（同一组控件里）
        self.sidebar_button = Gtk.ToggleButton(
            icon_name="sidebar-show-symbolic",
            tooltip_text="显示 / 隐藏侧边栏（F9）",
            # 每次启动一律收起侧边栏，不记忆上次的展开状态；
            # 用户可在应用内用 F9 / 头部按钮随时展开。
            active=False,
        )
        self.sidebar_button.connect("toggled", self._on_sidebar_toggled)
        header_start = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        header_start.append(self.sidebar_button)
        header_start.append(self.mode_box)
        # 打开远程文件：紧贴新建标签左侧（统一 WebDAV / SFTP 入口）
        self.remote_open_button = Gtk.Button(
            icon_name="folder-remote-symbolic",
            tooltip_text="打开远程文件（WebDAV / SFTP）",
        )
        self.remote_open_button.connect(
            "clicked", lambda *_: self.activate_action("win.remote-open", None)
        )
        header_start.append(self.remote_open_button)
        # 新建标签：紧贴三态模式按钮右侧，鼠标可达（键盘 Ctrl+N 仍有效）
        self.new_tab_button = Gtk.Button(
            icon_name="tab-new-symbolic", tooltip_text="新建标签（Ctrl+N）"
        )
        self.new_tab_button.connect(
            "clicked", lambda *_: self.activate_action("win.new-tab", None)
        )
        header_start.append(self.new_tab_button)
        # 撤销 / 重做按钮：灵敏度随缓冲区 can-undo / can-redo 属性自动同步
        self.undo_button = Gtk.Button(
            icon_name="edit-undo-symbolic", tooltip_text="撤销（Ctrl+Z）"
        )
        self.undo_button.connect("clicked", lambda *_: self.activate_action("win.undo", None))
        self.redo_button = Gtk.Button(
            icon_name="edit-redo-symbolic", tooltip_text="重做（Ctrl+Shift+Z）"
        )
        self.redo_button.connect("clicked", lambda *_: self.activate_action("win.redo", None))
        self.undo_button.set_sensitive(False)
        self.redo_button.set_sensitive(False)
        header_start.append(self.undo_button)
        header_start.append(self.redo_button)
        header.pack_start(header_start)

        # 命令菜单：分组 + 顶部搜索框 + 分组折叠（Ctrl+K 直接打开搜索）。
        # 折叠状态存 store meta（menu_collapsed_groups），与 sidebar_sort 同一先例。
        self.command_menu = CommandMenu(
            self._menu_sections,
            self._accel_for,
            load_collapsed=self._load_menu_collapsed,
            save_collapsed=self._save_menu_collapsed,
        )
        self.command_menu.connect("command", self._on_command)
        self.menu_button = Gtk.MenuButton(
            icon_name="open-menu-symbolic",
            tooltip_text="菜单与命令搜索（Ctrl+K）",
            primary=True,
            popover=self.command_menu,
        )
        header.pack_end(self.menu_button)

        # 鼠标可达的查找入口：键盘快捷键被环境吞掉时仍能使用
        self.find_button = Gtk.Button(
            icon_name="edit-find-symbolic", tooltip_text="查找（Ctrl+F）"
        )
        self.find_button.connect("clicked", lambda *_: self.activate_action("win.find", None))
        header.pack_end(self.find_button)

        # 立即同步入口（位于主题与查找之间）：触发 win.cloud-sync-now，
        # 最近一次同步状态写入 tooltip，鼠标可达、无需开命令菜单
        self.sync_button = Gtk.Button(
            icon_name="emblem-synchronizing-symbolic", tooltip_text="立即同步（WebDAV）"
        )
        self.sync_button.connect(
            "clicked", lambda *_: self.activate_action("win.cloud-sync-now", None)
        )
        header.pack_end(self.sync_button)

        # Markdown 工具栏开关（1.18.2，用户指定排在「主题」左侧）：
        # pack_end 后 packed 的更靠左，故在本按钮之后 pack 主题按钮——
        # 视觉顺序「本开关 | 主题 | 同步 | …」。默认关闭，打开后第二行
        # 工具栏常驻显示（不自动收回），状态持久化到 meta。
        self.md_toggle = Gtk.ToggleButton(
            label="Aa",
            tooltip_text="Markdown工具栏（Ctrl+G）",
        )
        # md-toggle 类：CSS 统一为 34×34（与图标按钮一致）+ normal 字重
        # （libadwaita 给所有 button 默认 bold，须显式覆盖）
        self.md_toggle.set_css_classes(["md-toggle", "md-header-btn"])

        # 文档大纲开关：排在「Aa」左侧，F8 或本按钮开合右侧栏；
        # 提示词只给名称与快捷键。
        self.outline_toggle = Gtk.ToggleButton(
            icon_name="view-list-bullet-symbolic",
            tooltip_text="文档大纲（F8）",
            active=self.store.get_meta("inline_outline_visible", "1") != "0",
        )
        self.outline_toggle.connect("toggled", self._on_outline_toggled)
        # 文档批注开关（1.18.52）：排在「文档大纲」右侧，Ctrl+F8 切到批注页；
        # 提示词仅名称与快捷键，无其它说明。
        self.annotation_toggle = Gtk.ToggleButton(
            icon_name="annotations-text-symbolic",
            tooltip_text="文档批注（Ctrl+F8）",
            active=False,
        )
        self.annotation_toggle.connect("toggled", self._on_annotation_toggled)
        self.md_toggle.connect("toggled", self._on_md_toolbar_toggled)

        # 日间 / 夜间主题切换（持久化到 meta，重启后保持）
        self.theme_button = Gtk.Button(
            icon_name="weather-clear-night-symbolic", tooltip_text="切换到夜间主题"
        )
        self.theme_button.connect("clicked", lambda *_: self.toggle_theme())
        header.pack_end(self.theme_button)
        header.pack_end(self.md_toggle)
        # pack_end 后 packed 的更靠左：先 pack 批注、再 pack 大纲 → 批注在大纲右侧
        header.pack_end(self.annotation_toggle)
        header.pack_end(self.outline_toggle)

        # 1.18.30：缩小标题栏按钮图标之间的间距。Adw.HeaderBar 的 start/end
        # 内部 Box spacing 固定 6px（结构：header→WindowHandle→CenterBox→
        # AdwGizmo→Gtk.Box，代码 set 的属性 CSS 改不动）；只精确到该层收 2px，
        # 不做深遍历——MenuButton 的 popover 里也有 Gtk.Box，误伤会打乱菜单布局。
        # 1.18.38：进一步收至 0（配合 CSS 把图标按钮 min-width 34→30），
        # 左上、右上两组图标间距一并压缩。
        _handle = header.get_first_child()        # WindowHandle
        _center = _handle.get_first_child() if _handle else None   # CenterBox
        _node = _center.get_first_child() if _center else None     # AdwGizmo / Bin / AdwGizmo
        while _node is not None:
            _box = _node.get_first_child()
            if isinstance(_box, Gtk.Box):
                _box.set_spacing(0)
            _node = _node.get_next_sibling()
        right.append(header)

        # 第二行工具栏：Markdown 格式化纯图标按钮常驻一行，置于标题栏正下方；
        # 默认隐藏，由标题栏开关控制。底色用主题变量（.md-row 见
        # application._APP_CSS），随编辑器明暗主题变化。窄窗口下由无滚动条
        # 的 ScrolledWindow 承接横向滚动，不挤压正文也不折行。
        mdicons.register()
        icon_by_kind = {kind: icon for icon, kind in EditorPage.MD_BUTTONS}
        self.md_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=2,
            css_classes=["md-row"],
        )
        self.md_tool_buttons: dict[str, Gtk.Button] = {}
        for gidx, group in enumerate(EditorPage.MD_GROUPS):
            if gidx:
                sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
                sep.set_css_classes(["md-row-sep"])
                self.md_row.append(sep)
            for kind in group:
                image = Gtk.Image.new_from_icon_name(icon_by_kind[kind])
                image.set_pixel_size(16)
                btn = Gtk.Button(child=image)
                btn.set_css_classes(["flat", "md-icon-btn"])
                btn.set_tooltip_text(EditorPage.MD_LABELS.get(kind, kind))
                btn.connect("clicked", self._on_md_toolbar_button, kind)
                self.md_row.append(btn)
                self.md_tool_buttons[kind] = btn
        self.md_undo_btn = self.md_tool_buttons["undo"]
        self.md_redo_btn = self.md_tool_buttons["redo"]
        self.md_row.set_visible(False)  # 默认关闭
        # AUTOMATIC 才允许子件宽度收缩并横向滚动（NEVER 会向上强制 729px
        # 最小宽度）；overlay scrolling 下滚动条常态不占位。
        self.md_row_scroll = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
            vscrollbar_policy=Gtk.PolicyType.NEVER,
            css_classes=["md-row-scroll"],
        )
        self.md_row_scroll.set_min_content_width(0)
        self.md_row_scroll.set_propagate_natural_width(False)
        self.md_row_scroll.set_hexpand(True)
        self.md_row_scroll.set_child(self.md_row)
        self.md_row_scroll.set_visible(False)
        right.append(self.md_row_scroll)

        # 标签栏
        self.tabview = Adw.TabView()
        self.tabbar = Adw.TabBar(view=self.tabview, autohide=False)
        self.tabbar.set_css_classes(["scratchpad-tabbar"])
        # 双击标签页 → 滚动回文档顶部（不改变光标/选区）
        tab_click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        tab_click.connect("released", self._on_tabbar_click)
        self.tabbar.add_controller(tab_click)
        self._tab_click = tab_click

        # ---- 标签页右键菜单（修订四十二）：Adw.TabView 的菜单模型完全由应用
        # 提供（上游源码核实：默认 None 即无菜单），因此直接给出自定义菜单。
        # setup-menu(page) 里按该页是否关联本机文件启用/禁用复制与重载项。
        self._tab_menu_page: Adw.TabPage | None = None
        tab_menu = Gio.Menu()
        tab_menu.append("复制目录路径", "win.tab-copy-dir")
        tab_menu.append("复制完整路径", "win.tab-copy-full")
        tab_menu.append("重新加载文件", "win.tab-reload-file")
        self.tabview.set_menu_model(tab_menu)
        self.tabview.connect("setup-menu", self._on_tab_menu_setup)

        self.tabview.connect("close-page", self._on_close_page)
        self.tabview.connect("notify::selected-page", self._on_selected_page)
        self.tabview.connect("page-reordered", lambda *_: self._persist_order())

        # 左侧原生停靠侧栏（1.18.9）：Gtk.Paned 横向分栏，侧栏为 start child，
        # 显隐时真正挤压/释放正文宽度（区别于旧 Overlay 浮层，不重排的旧决策作废）。
        # 侧栏隐藏时 Paned 的 start child 让出全部空间，正文占满（实测见 TEST_REPORT）。
        self.sidebar = Sidebar(self)
        self.sidebar.set_size_request(310, -1)
        self.sidebar_frame = Gtk.Box(css_classes=["sidebar-dock"])
        self.sidebar_frame.set_visible(False)  # 启动默认收起，与旧浮层策略一致
        self.sidebar_frame.append(self.sidebar)

        # 正文列（标签栏 + 编辑/预览区）：需要 hexpand/vexpand 才能在 overlay
        # 与内容列 Box 中拿到全部分配空间（GTK4 Box 子件默认不伸展）。
        content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True
        )
        content.append(self.tabbar)
        content.append(self.tabview)

        # 外原生式停靠：dock 已是窗口根，start=侧栏帧、end=内容列 right
        # （顶栏 / 工具栏 / 正文 overlay / 状态栏）。窗口缩放只伸缩内容列，
        # 侧栏保持拖拽出的宽度。
        self.dock.set_start_child(self.sidebar_frame)
        self.dock.set_end_child(right)
        self.dock.set_position(310)
        self.dock.set_resize_start_child(False)
        self.dock.set_shrink_start_child(False)
        # 记住用户拖拽出的宽度：非动画期由分隔条拖动改变 position 时更新目标，
        # 下次展开沿用。动画期 position 由 tick 驱动，不能当成用户拖拽。
        self.dock.connect("notify::position", self._on_dock_position)

        # 页内大纲栏（方案 B）：不再用 Overlay 浮层覆盖正文，内容列直接承载
        # tabbar/tabview；大纲栏由每个 EditorPage 内部的 outline_paned 占位挤压。
        right.append(content)

        # 状态栏（内容列末行，随侧栏挤压）
        right.append(self._build_statusbar())

        # 应用启动时的页内大纲显隐（默认展开，不沿用旧浮层偏好；启动无需动画）
        for page in self._pages.values():
            page.set_outline_visible(self.outline_toggle.get_active(), animate=False)
        self._sync_annotation_toggle()
        self._refresh_annotations_panel()

        self._rebuild_recent_menu()
        self.sidebar.refresh()

    def _build_statusbar(self) -> Gtk.Box:
        # 1.18.30：压缩高度（按钮 20px + 边距 2px，见 _APP_CSS）
        bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=12,
            css_classes=["toolbar", "scratchpad-statusbar"],
            margin_start=12, margin_end=12,
            margin_top=2, margin_bottom=2,
        )
        self._stats_cache = (0, 0)
        self.stats_label = Gtk.Label(
            label="Ln 1, Col 1 · 字符 0 · 词 0", css_classes=["dim-label"]
        )
        bar.append(self.stats_label)

        self.format_button = Gtk.MenuButton(label="TXT", tooltip_text="切换文档格式")
        self.format_button.set_menu_model(self._build_format_menu())
        bar.append(self.format_button)

        # 自动换行开关（修订六十 1.18.7）：紧邻文档格式按钮；初始态由
        # _build_actions 按 meta「word_wrap」校准（set_active 与动作对齐，
        # _on_wrap_button 幂等，不会循环回写）。
        self.wrap_button = Gtk.ToggleButton(
            label="换行",
            tooltip_text="自动换行开关：开启时按词边界折行、放不下的长串强制折行；"
            "关闭后长行横向滚动",
        )
        self.wrap_button.connect("toggled", self._on_wrap_button)
        bar.append(self.wrap_button)

        # 分屏滚动同步开关（1.18.33）：紧邻「换行」；初始态由
        # _build_actions 按 meta「scroll_sync」校准（默认开，维持既有行为）。
        self.scroll_sync_button = Gtk.ToggleButton(
            label="同步",
            tooltip_text="分屏滚动同步开关：开启时分屏下源码与预览双向跟随、光标移动带动预览；"
            "关闭后两者互不带动",
        )
        self.scroll_sync_button.connect("toggled", self._on_sync_button)
        bar.append(self.scroll_sync_button)

        # 一键折叠 / 展开（1.18.48）：有折叠时全部展开，否则全部折叠
        self.fold_button = Gtk.Button(
            label="折叠",
            tooltip_text="一键折叠全部段落 / 代码块；已折叠时点击全部展开",
        )
        self.fold_button.connect("clicked", lambda *_: self.toggle_fold_all())
        bar.append(self.fold_button)

        self.save_icon = Gtk.Image(icon_name="object-select-symbolic", css_classes=["dim-label"])
        self.save_label = Gtk.Label(label="已保存", css_classes=["dim-label"])
        # 状态栏瞬时消息（1.18.42）：替代弹框式 toast，常态空文本不占宽度
        self._status_msg = Gtk.Label(
            css_classes=["dim-label"], xalign=1,
            ellipsize=Pango.EllipsizeMode.END, max_width_chars=48,
        )
        self._status_msg_timer: int | None = None
        spacer = Gtk.Box(hexpand=True)
        bar.append(spacer)
        bar.append(self._status_msg)
        bar.append(self.save_icon)
        bar.append(self.save_label)
        return bar

    def show_status(self, text: str, timeout: float = 4.0) -> None:
        """提示消息显示在底部状态栏（替代弹框式 toast），timeout 秒后清除。"""
        msg = getattr(self, "_status_msg", None)
        if msg is None:
            return  # 状态栏尚未构建（启动极早期），丢弃
        msg.set_text(text)
        msg.add_css_class("status-flash")
        if self._status_msg_timer:
            GLib.source_remove(self._status_msg_timer)
        self._status_msg_timer = GLib.timeout_add(
            int((timeout if timeout > 0 else 8.0) * 1000), self._clear_status_message
        )

    def _clear_status_message(self) -> bool:
        self._status_msg_timer = None
        self._status_msg.set_text("")
        self._status_msg.remove_css_class("status-flash")
        return False

    def _build_format_menu(self) -> Gio.Menu:
        menu = Gio.Menu()
        for title, fmts in formats.FORMAT_MENU_SECTIONS:
            section = Gio.Menu()
            for fmt in fmts:
                label = formats.FORMAT_NAMES[fmt]
                section.append(label, f"win.set-format::{fmt}")
            menu.append_section(title, section)
        return menu

    # ================================================================== 命令菜单

    MENU_COLLAPSED_KEY = "menu_collapsed_groups"

    def _load_menu_collapsed(self) -> set[str]:
        """读取命令菜单折叠分组记忆；无记忆时用内置默认（折叠「工具」）。"""
        raw = self.store.get_meta(self.MENU_COLLAPSED_KEY)
        if raw is None:
            return set(DEFAULT_COLLAPSED)
        return {t for t in raw.split(",") if t}

    def _save_menu_collapsed(self, collapsed: set[str]) -> None:
        self.store.set_meta(self.MENU_COLLAPSED_KEY, ",".join(sorted(collapsed)))

    def _menu_sections(self) -> list[CommandSection]:
        """5 个静态分组 + 动态「已关闭」「片段」+ 无组头独立命令行；每次打开现算。

        1.18.36：设置改为独立弹框（浏览态只留「设置…」一条入口，另有 search_only
        平铺表供 Ctrl+K 命中具体设置项）；「关于 Inksolk」「退出」为无组头尾行。
        """
        sections = [
            CommandSection(
                "文档",
                [
                    Command("新建标签", "win.new-tab", keywords="new tab 新建 笔记"),
                    Command("打开本机文件…", "win.open-file", keywords="open 打开 文件"),
                    Command("打开远程文件", "win.remote-open", keywords="webdav sftp ssh remote 远程 打开"),
                    Command("保存到本机文件", "win.save-file", keywords="save 保存 写入"),
                    *[
                        Command(
                            f"保存编码：{label}",
                            "win.doc-encoding",
                            token,
                            keywords=f"encoding charset 编码 UTF GBK BOM {label}",
                        )
                        for label, token in doc_encoding.ENCODING_CHOICES
                    ],
                    *[
                        Command(
                            f"换行符：{label}",
                            "win.doc-line-ending",
                            token,
                            keywords=f"line ending 换行 CRLF LF {label}",
                        )
                        for label, token in doc_encoding.LINE_ENDING_CHOICES
                    ],
                    Command("重命名标签", "win.rename-tab", keywords="rename 改名"),
                    Command("插入图片…", "win.insert-image", keywords="image 图片 插图"),
                    Command("导出为 PDF…", "win.export-pdf", keywords="pdf 导出 打印 export"),
                ],
            ),
            CommandSection(
                "编辑",
                [
                    Command("撤销", "win.undo", keywords="undo 撤销"),
                    Command("重做", "win.redo", keywords="redo 重做"),
                    Command("查找…", "win.find", keywords="find search 搜索 查找"),
                    Command("查找与替换…", "win.replace", keywords="replace 替换"),
                    Command("跳转到行…", "win.goto-line", keywords="goto line 行号 跳转"),
                    Command("快速跳转…", "win.goto-anything", keywords="goto anything fuzzy 模糊 快速 搜索 文件 符号"),
                    Command("注释 / 取消注释", "win.comment-toggle", keywords="comment uncomment 注释 取消注释 代码 # //"),
                    Command("添加批注…", "win.annotation-add", keywords="annotation comment note 批注 备注 评论 审阅"),
                    Command("查看批注…", "win.annotations", keywords="annotations notes 批注 备注 评论 审阅 列表"),
                    Command("关闭标签", "win.close-tab", keywords="close 关闭"),
                    Command("永久删除当前文档…", "win.delete-doc", keywords="delete 删除"),
                ],
            ),
            CommandSection(
                "行操作",
                [
                    Command("重复此行", "win.line-duplicate", keywords="line duplicate 重复 行"),
                    Command("删除此行", "win.line-delete", keywords="line delete 删除 行"),
                    Command("上移此行", "win.line-move-up", keywords="line move up 上移 行"),
                    Command("下移此行", "win.line-move-down", keywords="line move down 下移 行"),
                    Command("分割此行", "win.line-split", keywords="line split 分割 断行"),
                    Command("合并选取行", "win.line-join", keywords="line join 合并 行"),
                    Command("上方插入空行", "win.line-insert-above", keywords="line insert blank 上方 空行"),
                    Command("下方插入空行", "win.line-insert-below", keywords="line insert blank 下方 空行"),
                    Command("删除重复行", "win.line-dedup", keywords="line dedup 去重 重复行"),
                    Command("删除空行", "win.line-blank", keywords="line blank 空行 删除"),
                    Command("增加行号", "win.line-add-line-numbers", keywords="line number 行号 编号"),
                    Command("删除行首尾空格", "win.line-strip-lines", keywords="strip trim 首尾 空格 空白"),
                    *[
                        Command(
                            f"行排序：{label}",
                            "win.line-sort",
                            mode,
                            keywords=f"line sort 行排序 {label}",
                        )
                        for mode, label in lineops.SORT_LABELS.items()
                    ],
                ],
            ),
            CommandSection(
                "视图",
                [
                    Command("显示 / 隐藏侧边栏", "win.toggle-sidebar", keywords="sidebar 侧栏"),
                    Command("显示 / 隐藏文档大纲（F8）", "win.toggle-outline", keywords="outline 大纲 目录 toc"),
                    Command("文档批注（Ctrl+F8）", "win.toggle-annotations", keywords="annotation notes 批注 备注 审阅"),
                    Command("全部折叠", "win.fold-all", keywords="fold 折叠 全部 收起"),
                    Command("全部展开", "win.unfold-all", keywords="unfold 展开 全部"),
                ],
            ),
            CommandSection(
                "工具",
                [
                    Command("对比文档…", "win.compare", keywords="compare diff 对比 差异 文档"),
                    Command("版本历史…", "win.versions", keywords="version history 版本 历史 快照 恢复 restore"),
                    Command("格式化排版", "win.format-doc", keywords="format 格式化 排版"),
                    Command("管道外部命令…", "win.pipe", keywords="pipe filter 管道 外部命令 sort awk"),
                    Command("HEX编辑器", "win.hex-open", keywords="hex binary 十六进制 二进制 字节 编辑"),
                    Command("简体 → 繁体", "win.convert-s2t", keywords="convert 简繁 繁体"),
                    Command("繁体 → 简体", "win.convert-t2s", keywords="convert 简繁 简体"),
                    Command("在目录中搜索…", "win.fs-search", keywords="search 目录 搜索 files"),
                    Command("目录批量替换…", "win.fs-replace", keywords="replace 目录 替换 files"),
                    Command("清除已关闭的笔记…", "win.purge-closed", keywords="purge 清除 已关闭 回收 清理 历史"),
                    Command("清理并压缩数据库", "win.maintenance", keywords="maintenance 清理 孤儿 vacuum 压缩 数据库 空间"),
                    Command("立即同步", "win.cloud-sync-now", keywords="webdav cloud sync 同步 云 now"),
                ],
            ),
        ]

        if self._closed_docs:
            sections.append(
                CommandSection(
                    "已关闭",
                    [
                        Command(
                            (d.title[:32] + "…") if len(d.title) > 32 else d.title or "未命名",
                            "win.reopen-doc",
                            d.id,
                            keywords="reopen 重开 已关闭",
                        )
                        for d in self._closed_docs
                    ],
                )
            )

        if self.snippets:
            sections.append(
                CommandSection(
                    "片段",
                    [
                        Command(
                            s.name,
                            f"win.snippet-{s.id}",
                            keywords=f"snippet 片段 {s.accel}",
                        )
                        for s in self.snippets
                    ],
                )
            )

        # 1.18.36：设置改为独立弹框（Ctrl+, 或此入口），浏览态只留一条；
        # 各具体设置项以 search_only 平铺表供 Ctrl+K 命中并聚焦弹框对应行。
        # 1.18.38：设置… / 关于 / 退出三条无组头独立尾行一律不加分隔行、
        # 不预选灰底，三者视觉完全一致（用户要求「跟关于、退出一致」）。
        sections.append(
            CommandSection(
                "",
                [Command("设置…", "win.settings", keywords="settings 设置 偏好 preferences 选项")],
                header=False,
            )
        )
        sections.append(
            CommandSection(
                "",
                [
                    Command("关于 Inksolk", "app.about", keywords="about 关于 版本"),
                    Command("退出", "app.quit", keywords="quit 退出 关闭应用"),
                ],
                header=False,
            )
        )
        sections.append(
            CommandSection(
                "",
                [
                    Command("分屏滚动同步（开 / 关）", "win.settings-focus", "scroll_sync",
                            keywords="scroll sync 滚动 同步 分屏"),
                    Command("自动换行（开 / 关）", "win.settings-focus", "word_wrap",
                            keywords="wrap 换行 折行 自动换行"),
                    Command("主题：跟随系统 / 日间 / 夜间", "win.settings-focus", "color_scheme",
                            keywords="theme 主题 日间 夜间 深色 暗色"),
                    Command("默认打开模式：源码 / 分屏 / 预览", "win.settings-focus", "default_open_mode",
                            keywords="default mode 默认 打开 模式 源码 分屏 预览 source split preview"),
                    Command("高亮光标行", "win.settings-focus", "highlight_current_line",
                            keywords="highlight 当前行 高亮 光标 行"),
                    Command("全屏模式", "win.settings-focus", "fullscreen",
                            keywords="fullscreen 全屏 F11"),
                    Command("无边框模式", "win.settings-focus", "borderless",
                            keywords="borderless 无边框 隐藏框体 标题栏 CTRL+ALT+B"),
                    Command("Markdown 工具栏", "win.settings-focus", "md_toolbar",
                            keywords="markdown toolbar 工具条 工具栏 Ctrl+G"),
                    Command("显示 / 隐藏侧边栏", "win.settings-focus", "sidebar_visible",
                            keywords="sidebar 侧栏 显示 隐藏"),
                    Command("显示 / 隐藏文档大纲栏", "win.settings-focus", "inline_outline_visible",
                            keywords="outline 大纲 目录 显示 隐藏"),
                    Command("打字机模式：光标行固定跟随", "win.settings-focus", "typewriter",
                            keywords="typewriter 打字机 滚动 跟随 居中 固定"),
                    Command("行遮罩：非当前行褪色退后", "win.settings-focus", "paragraph_dim",
                            keywords="typewriter 打字机 遮罩 褪色 虚化 专注 dim 行"),
                    Command("打字机光标行位置", "win.settings-focus", "typewriter_align",
                            keywords="typewriter 打字机 位置 居中 视口"),
                    Command("设置宽度", "win.settings-focus", "writing_width",
                            keywords="writing 写作 专注 居中 满宽 宽度 width"),
                ],
                header=False,
                search_only=True,
            )
        )
        return sections

    def _accel_for(self, action: str) -> str:
        app = self.get_application()
        if app is None:
            return ""
        accels = app.get_accels_for_action(action)
        return format_accel(accels[0]) if accels else ""

    def _on_command(self, _menu, command: Command) -> None:
        target = GLib.Variant.new_string(command.target) if command.target else None
        if command.action.startswith("app."):
            app = self.get_application()
            if app is not None:
                app.activate_action(command.action[4:], target)
            return
        self.activate_action(command.action, target)

    def open_command_menu(self) -> None:
        """Ctrl+K：直接弹出命令搜索。"""
        self.command_menu.popup_with_search()

    def open_compare(self) -> None:
        """打开独立只读对比窗口（笔记库 ↔ 磁盘文件，滚动联动）。"""
        from .compare import CompareWindow

        if self._compare_window is not None and self._compare_window.get_visible():
            self._compare_window.present()
            return
        win = CompareWindow(self, self.store)
        self._compare_window = win
        win.connect("close-request", self._on_compare_closed)
        win.present()

    def _on_compare_closed(self, _win) -> bool:
        self._compare_window = None
        return False

    # ================================================================== 版本历史

    def open_versions_history(self) -> None:
        """打开当前文档的版本历史弹框（快照在手动保存时生成）。"""
        from . import versions as _versions
        from .versions_dialog import VersionDiffWindow, VersionsDialog

        page = self._current_page()
        if page is None:
            return
        items = _versions.list_versions(page.doc_id)
        dlg = VersionsDialog(
            doc_title=page.title or "未命名",
            on_compare=self._on_version_compare,
            on_restore=self._on_version_restore,
        )
        dlg.refresh(items)
        self._versions_dialog = dlg
        dlg.present(self)

    def _on_version_compare(self, path) -> None:
        """当前内容 ↔ 选中快照的双栏只读 diff。"""
        from . import versions as _versions
        from .versions_dialog import VersionDiffWindow

        page = self._current_page()
        if page is None:
            return
        try:
            version_text = _versions.read_version(path)
        except OSError as exc:
            self.show_status(f"读取快照失败：{exc}", 0)
            return
        win = VersionDiffWindow(
            self,
            left_text=page.snapshot_text(),
            right_text=version_text,
            left_label=f"当前（{page.title or '未命名'}）",
            right_label=str(path.stem),
        )
        win.present()

    def _on_version_restore(self, path, text: str | None) -> None:
        """恢复快照到编辑器：恢复前先拍「恢复前」快照，再整篇替换并立即入库。"""
        from . import versions as _versions

        page = self._current_page()
        if page is None:
            return
        if text is None:
            self.show_status("读取快照失败，未做任何改动", 0)
            return
        _ext = {"md": "md", "html": "html"}.get(page.format, page.format)
        try:
            _versions.snapshot(page.doc_id, page.snapshot_text(), ext=_ext)
        except OSError:
            pass
        page.buffer.set_text(text)
        start = page.buffer.get_start_iter()
        page.buffer.place_cursor(start)
        self._save_page(page, wait=True)
        self.show_status("已恢复到所选版本，可继续编辑（恢复前的内容已另存为快照）", 6)
        if self._versions_dialog is not None:
            self._versions_dialog.refresh(_versions.list_versions(page.doc_id))

    # ================================================================== 设置弹框

    def open_settings(self, focus_key: str | None = None) -> None:
        """打开独立设置弹框；focus_key 供 Ctrl+K 命中具体设置项后聚焦。"""
        if self._settings_dialog is None:
            self._settings_dialog = SettingsDialog(
                self._settings_columns(), self._settings_links()
            )
        else:
            self._settings_dialog.refresh()
        self._settings_dialog.present(self)
        if focus_key:
            GLib.idle_add(self._settings_dialog.focus_setting, focus_key)

    def _settings_links(self) -> tuple[SettingsLink, ...]:
        return (
            SettingsLink("片段与自动补全…", self.manage_snippets),
            SettingsLink("云同步设置…", self.show_cloud_settings),
            SettingsLink("键盘快捷键", self.show_shortcuts),
        )

    def _settings_columns(self) -> tuple[SettingsColumn, ...]:
        """横版三列的设置项定义，get/set 一律复用现有偏好落地路径。"""
        return (
            SettingsColumn(
                "显示与外观",
                (
                    ChoiceSetting(
                        "color_scheme", "主题", "跟随系统 / 日间 / 夜间",
                        (("default", "跟随系统"), ("light", "日间"), ("dark", "夜间")),
                        lambda: getattr(self, "_color_scheme", "default"),
                        self._apply_color_scheme,
                    ),
                    ChoiceSetting(
                        "default_open_mode", "默认打开模式", "新建 / 打开文档时的初始视图，全局生效",
                        ((MODE_SOURCE, "源码"), (MODE_SPLIT, "分屏"), (MODE_PREVIEW, "预览")),
                        lambda: self._default_open_mode,
                        self.set_default_open_mode,
                    ),
                    ToggleSetting(
                        "highlight_current_line", "高亮光标行", "突出显示当前编辑行",
                        lambda: self._highlight_action.get_state().get_boolean(),
                        self.set_highlight_current_line,
                    ),
                    ToggleSetting(
                        "fullscreen", "全屏模式", "会话级，不记忆",
                        self.is_fullscreen,
                        lambda on: self.toggle_fullscreen() if on != self.is_fullscreen() else None,
                    ),
                    ToggleSetting(
                        "borderless", "无边框模式", "隐藏标题栏，Ctrl+Alt+B 恢复",
                        self._borderless,
                        self.set_borderless,
                    ),
                    ToggleSetting(
                        "md_toolbar", "Markdown 工具栏", "编辑区第二行格式按钮，Ctrl+G",
                        lambda: self.md_toggle.get_active(),
                        lambda on: self.md_toggle.set_active(on),
                    ),
                ),
            ),
            SettingsColumn(
                "编辑与滚动",
                (
                    ToggleSetting(
                        "word_wrap", "自动换行", "词边界折行，长串强制折行",
                        self._wrap_on,
                        self.set_wrap,
                    ),
                    ToggleSetting(
                        "code_block_wrap", "代码块自动换行", "预览页代码块默认折行，长行不横向滚动",
                        lambda: self._code_block_wrap,
                        self.set_code_block_wrap,
                    ),
                    ToggleSetting(
                        "scroll_sync", "分屏滚动同步", "关闭时源码与预览互不带动",
                        self._scroll_sync_on,
                        self.set_scroll_sync,
                    ),
                    ToggleSetting(
                        "sidebar_visible", "显示侧边栏", "F9 切换",
                        lambda: self._sidebar_shown,
                        lambda on: self.toggle_sidebar() if on != self._sidebar_shown else None,
                    ),
                    ToggleSetting(
                        "inline_outline_visible", "显示文档大纲栏", "F8 切换",
                        lambda: self.outline_toggle.get_active(),
                        lambda on: self.outline_toggle.set_active(on),
                    ),
                ),
            ),
            SettingsColumn(
                "专注写作",
                (
                    ToggleSetting(
                        "typewriter", "打字机模式", "光标行固定于视口百分比处跟随",
                        self._typewriter,
                        self.set_typewriter,
                    ),
                    ToggleSetting(
                        "paragraph_dim", "行遮罩", "非当前行褪色退后",
                        lambda: self._dim_action.get_state().get_boolean(),
                        self.set_paragraph_dim,
                    ),
                    ChoiceSetting(
                        "typewriter_align", "光标行位置", "视口百分比",
                        tuple((p, f"{p}%") for p in TYPEWRITER_ALIGNS),
                        lambda: self._align_action.get_state().get_string(),
                        self.set_typewriter_align,
                    ),
                    ChoiceSetting(
                        "writing_width", "设置宽度", "源码与预览同时生效",
                        (("off", "关闭（满宽）"), ("85", "居中 85%"),
                         ("75", "居中 75%"), ("50", "居中 50%")),
                        lambda: self._writing_mode,
                        self.set_writing_mode,
                    ),
                ),
            ),
        )

    def _rebuild_recent_menu(self) -> None:
        """刷新「已关闭」缓存；命令菜单每次打开都会重读，无需重建模型。"""
        closed = [d for d in self.store.all_documents() if d.state == "closed"]
        closed.sort(key=lambda d: d.updated_at, reverse=True)
        self._closed_docs = closed[:10]

    # ================================================================== 动作

    def _build_actions(self) -> None:
        def add(name, callback, param_type=None):
            action = Gio.SimpleAction.new(name, param_type)
            action.connect("activate", callback)
            self.add_action(action)
            return action

        add("new-tab", lambda *_: self.new_tab())
        add("open-file", lambda *_: self.open_file())
        add("remote-open", lambda *_: self.open_remote_file())
        add("dav-open", lambda *_: self.open_dav_file())
        add("sftp-open", lambda *_: self.open_sftp_file())
        add("save-file", lambda *_: self.save_active_to_file())
        add("close-tab", lambda *_: self.close_current_tab())
        add("rename-tab", lambda *_: self.rename_current())
        add("insert-image", lambda *_: self.choose_image())
        add("export-pdf", lambda *_: self.export_pdf())
        add("toggle-sidebar", lambda *_: self.toggle_sidebar())
        add("toggle-outline", lambda *_: self.toggle_outline())
        add("toggle-annotations", lambda *_: self.toggle_annotations())
        add("fold-all", lambda *_: self._fold_all())
        add("unfold-all", lambda *_: self._unfold_all())
        add("toggle-fullscreen", lambda *_: self.toggle_fullscreen())
        add("toggle-borderless", lambda *_: self.toggle_borderless())
        add(
            "sidebar-view",
            lambda _a, value: self.show_sidebar_view(value.get_string()),
            GLib.VariantType.new("s"),
        )
        add("find", lambda *_: self._current_page() and self._current_page().show_search(False))
        add("replace", lambda *_: self._current_page() and self._current_page().show_search(True))
        add("goto-line", lambda *_: self.open_goto_line())
        add("goto-anything", lambda *_: self.open_goto_anything())
        add(
            "doc-encoding",
            lambda _a, value: self.set_doc_encoding_choice(value.get_string()),
            GLib.VariantType.new("s"),
        )
        add(
            "doc-line-ending",
            lambda _a, value: self.set_doc_line_ending_choice(value.get_string()),
            GLib.VariantType.new("s"),
        )
        add("fs-search", lambda *_: self.open_folder_search())
        add("fs-replace", lambda *_: self.open_folder_replace())
        add("compare", lambda *_: self.open_compare())
        add("versions", lambda *_: self.open_versions_history())
        add("save-now", lambda *_: self.save_active_now())
        add("delete-doc", lambda *_: self.delete_current_document())
        add("purge-closed", lambda *_: self.purge_closed_documents())
        add("maintenance", lambda *_: self.run_maintenance())
        add("cloud-sync-settings", lambda *_: self.show_cloud_settings())
        add("cloud-sync-now", lambda *_: self.sync_now_or_settings())
        add("toggle-sidebar-autohide", lambda *_: self.toggle_sidebar_autohide())
        add("shortcuts", lambda *_: self.show_shortcuts())
        add("manage-snippets", lambda *_: self.manage_snippets())
        add("toggle-theme", lambda *_: self.toggle_theme())
        add("command-menu", lambda *_: self.open_command_menu())
        add("settings", lambda *_: self.open_settings())
        add(
            "settings-focus",
            lambda _a, value: self.open_settings(value.get_string()),
            GLib.VariantType.new("s"),
        )
        add("next-tab", lambda *_: self.step_tab(1))
        add("prev-tab", lambda *_: self.step_tab(-1))
        add("toggle-mode", lambda *_: self.toggle_source_preview())
        add("reopen-doc", self._on_reopen_doc, GLib.VariantType.new("s"))
        add("set-format", self._on_set_format, GLib.VariantType.new("s"))
        add("format-doc", lambda *_: self.format_current_doc())
        add("comment-toggle", lambda *_: self.toggle_comment())
        add("annotations", lambda *_: self.open_annotations())
        add("annotation-add", lambda *_: self.open_annotations(add_focus=True))
        add("hex-open", lambda *_: self.open_hex_editor())
        add("pipe", lambda *_: self.open_pipe_dialog())
        add("convert-s2t", lambda *_: self.convert_current_doc("s2t"))
        add("convert-t2s", lambda *_: self.convert_current_doc("t2s"))
        add("undo", lambda *_: self.undo_current(redo=False))
        add("redo", lambda *_: self.undo_current(redo=True))
        for op in lineops.LINE_OPS:
            if op == "sort":
                add(
                    "line-sort",
                    lambda _a, value: self.run_line_op("sort", value.get_string()),
                    GLib.VariantType.new("s"),
                )
            else:
                add(f"line-{op}", lambda *_args, op=op: self.run_line_op(op))
        # Markdown 格式化（修订四十二）：悬浮工具条与命令面板共用入口
        add(
            "md-format",
            lambda _a, value: self._current_page() is not None
            and self._current_page().md_format(value.get_string()),
            GLib.VariantType.new("s"),
        )
        # 标签右键菜单（setup-menu 已按关联文件启用/禁用，此处兜底判空）
        self._act_tab_copy_dir = add(
            "tab-copy-dir", lambda *_: self._copy_tab_path(full=False)
        )
        self._act_tab_copy_full = add(
            "tab-copy-full", lambda *_: self._copy_tab_path(full=True)
        )
        self._act_tab_reload = add(
            "tab-reload-file", lambda *_: self._reload_tab_file()
        )

        mode_action = Gio.SimpleAction.new_stateful(
            "view-mode", GLib.VariantType.new("s"),
            GLib.Variant.new_string(self._default_open_mode),
        )

        def on_mode(action, value):
            self.set_mode(value.get_string())

        mode_action.connect("activate", on_mode)
        self.add_action(mode_action)

        # 写作模式（stateful 字符串：off / 50 / 75 / 85，菜单项自动显示选中态）
        saved = self.store.get_meta("writing_width", "off") or "off"
        if saved not in WRITING_CYCLE:
            saved = "off"
        self._writing_mode = saved
        writing_action = Gio.SimpleAction.new_stateful(
            "writing-mode", GLib.VariantType.new("s"), GLib.Variant.new_string(saved)
        )
        writing_action.connect("activate", self._on_writing_mode)
        self.add_action(writing_action)
        self._writing_action = writing_action
        add("cycle-writing-mode", lambda *_: self.cycle_writing_mode())

        # 打字机模式（stateful bool：光标行固定于视口百分比处跟随滚动）
        saved_tw = (self.store.get_meta("typewriter", "0") or "0") == "1"
        typewriter_action = Gio.SimpleAction.new_stateful(
            "typewriter-mode", None, GLib.Variant.new_boolean(saved_tw)
        )
        typewriter_action.connect("activate", self._on_typewriter_mode)
        self.add_action(typewriter_action)
        self._typewriter_action = typewriter_action
        add(
            "toggle-typewriter",
            lambda *_: self.set_typewriter(not self._typewriter()),
        )

        # 行遮罩（可独立于跟随滚动；stateful bool）
        saved_dim = (self.store.get_meta("paragraph_dim", "0") or "0") == "1"
        dim_action = Gio.SimpleAction.new_stateful(
            "paragraph-dim", None, GLib.Variant.new_boolean(saved_dim)
        )
        dim_action.connect("activate", self._on_paragraph_dim)
        self.add_action(dim_action)
        self._dim_action = dim_action

        # 当前行高亮（stateful bool，默认开：GtkSourceView 内置 current-line）
        saved_hl = (self.store.get_meta("highlight_current_line", "1") or "1") != "0"
        hl_action = Gio.SimpleAction.new_stateful(
            "highlight-current-line", None, GLib.Variant.new_boolean(saved_hl)
        )
        hl_action.connect("activate", self._on_highlight_line)
        self.add_action(hl_action)
        self._highlight_action = hl_action

        # 自动换行开关（stateful bool，修订六十 1.18.7：开 = 词边界折行、放不下
        # 的长串强制折行（WORD_CHAR，修复列操作后长串不折）；关 = 不换行）。
        saved_wrap = (self.store.get_meta("word_wrap", "1") or "1") != "0"
        wrap_action = Gio.SimpleAction.new_stateful(
            "wrap-mode", None, GLib.Variant.new_boolean(saved_wrap)
        )
        wrap_action.connect("activate", self._on_wrap_mode)
        self.add_action(wrap_action)
        self._wrap_action = wrap_action
        add("toggle-wrap", lambda *_: self.set_wrap(not self._wrap_on()))
        # 代码块自动换行全局默认（1.18.43）：默认关（现状不折行），永久生效
        self._code_block_wrap = (self.store.get_meta("code_block_wrap", "0") or "0") == "1"
        # 状态栏「换行」按钮与动作状态对齐（_build_statusbar 先于本方法构建）
        if self.wrap_button is not None:
            self.wrap_button.set_active(saved_wrap)
        self._apply_wrap_to_pages()

        # 分屏滚动同步开关（1.18.33）：stateful bool，默认开；关闭时双向滚动
        # 同步与光标跟随一并停用（Q1 拍板）。
        saved_sync = (self.store.get_meta("scroll_sync", "1") or "1") != "0"
        sync_action = Gio.SimpleAction.new_stateful(
            "scroll-sync", None, GLib.Variant.new_boolean(saved_sync)
        )
        sync_action.connect("activate", self._on_sync_mode)
        self.add_action(sync_action)
        self._sync_action = sync_action
        add("toggle-scroll-sync", lambda *_: self.set_scroll_sync(not self._scroll_sync_on()))
        if self.scroll_sync_button is not None:
            self.scroll_sync_button.set_active(saved_sync)
        self._apply_scroll_sync_to_pages()

        # Markdown 工具栏开关（1.18.30：Ctrl+G 或标题栏「Aa」；stateful bool，
        # activate 时取反 → 回调里经 md_toggle.set_active 走同一条持久化路径）
        saved_md = (self.store.get_meta("md_toolbar_visible", "0") or "0") == "1"
        md_action = Gio.SimpleAction.new_stateful(
            "md-toolbar", None, GLib.Variant.new_boolean(saved_md)
        )
        md_action.connect("activate", self._on_md_toolbar_action)
        self.add_action(md_action)
        self._md_action = md_action
        if self.md_toggle is not None:
            self.md_toggle.set_active(saved_md)

        # 光标行位置（stateful 字符串：视口百分比）
        saved_align = self.store.get_meta("typewriter_align", "33") or "33"
        if saved_align not in TYPEWRITER_ALIGNS:
            saved_align = "33"
        align_action = Gio.SimpleAction.new_stateful(
            "typewriter-align",
            GLib.VariantType.new("s"),
            GLib.Variant.new_string(saved_align),
        )
        align_action.connect("activate", self._on_typewriter_align)
        self.add_action(align_action)
        self._align_action = align_action

        for index in range(1, 10):
            add(
                f"goto-{index}",
                lambda _a, _v, i=index: self.goto_tab(i - 1),
            )

    # ================================================================== 片段

    def _init_snippets(self) -> None:
        """启动时载入片段，并回放“被改绑的核心快捷键”记录。"""
        self.snippets = snippets.loads(self.store.get_meta(snippets.META_KEY))
        self._apply_accel_overrides()
        self._rebuild_snippet_actions()

    def _apply_accel_overrides(self) -> None:
        raw = self.store.get_meta(snippets.OVERRIDES_KEY)
        app = self.get_application()
        if app is None or not raw:
            return
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return
        if not isinstance(data, dict):
            return
        for action, accels in data.items():
            if isinstance(accels, list):
                app.set_accels_for_action(action, [str(a) for a in accels])

    def _save_accel_overrides(self) -> None:
        app = self.get_application()
        if app is None:
            return
        data: dict[str, list[str]] = {}
        for action, defaults in keymap.ACCELS.items():
            live = list(app.get_accels_for_action(action))
            if {snippets.canonical_accel(a) for a in live} != {
                snippets.canonical_accel(a) for a in defaults
            }:
                data[action] = live
        self.store.set_meta(
            snippets.OVERRIDES_KEY, json.dumps(data, ensure_ascii=False), wait=True
        )

    def _rebuild_snippet_actions(self) -> None:
        """按当前片段列表重建 `win.snippet-<id>` 动作与加速键。"""
        app = self.get_application()
        for full in self._snippet_actions:
            if app is not None:
                app.set_accels_for_action(full, [])
            self.remove_action(full.split(".", 1)[1])
        self._snippet_actions.clear()
        for snippet in self.snippets:
            name = f"snippet-{snippet.id}"
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", self._on_snippet_activate, snippet.id)
            self.add_action(action)
            full = f"win.{name}"
            self._snippet_actions.append(full)
            if app is not None:
                app.set_accels_for_action(full, [snippet.accel] if snippet.accel else [])

    def save_snippets(self) -> None:
        self.store.set_meta(snippets.META_KEY, snippets.dumps(self.snippets), wait=True)
        self._rebuild_snippet_actions()

    def accel_owner(self, accel: str, *, exclude: str = "") -> tuple[str, str] | None:
        """accel 已被占用时返回 (动作名, 人话说明)。`exclude` 用于忽略正在编辑的片段。"""
        target = snippets.canonical_accel(accel)
        if not target:
            return None
        for snippet in self.snippets:
            if snippet.id == exclude or not snippet.accel:
                continue
            if snippets.canonical_accel(snippet.accel) == target:
                return (f"win.snippet-{snippet.id}", f"片段「{snippet.name}」")
        app = self.get_application()
        if app is None:
            return None
        for action in keymap.ACCELS:
            live = app.get_accels_for_action(action)
            if any(snippets.canonical_accel(a) == target for a in live):
                return (action, keymap.label_for(action))
        return None

    def release_accel(self, action: str) -> None:
        """把某个动作占用的加速键全部解除（片段被覆盖或用户选择改绑时调用）。"""
        app = self.get_application()
        if app is None:
            return
        if action.startswith("win.snippet-"):
            sid = action.split("win.snippet-", 1)[1]
            for snippet in self.snippets:
                if snippet.id == sid:
                    snippet.accel = ""
            self.save_snippets()
            return
        app.set_accels_for_action(action, [])
        self._save_accel_overrides()

    def overridden_accel_count(self) -> int:
        raw = self.store.get_meta(snippets.OVERRIDES_KEY)
        if not raw:
            return 0
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return 0
        if not isinstance(data, dict):
            return 0
        return sum(1 for value in data.values() if not value)

    def restore_default_accels(self) -> None:
        """还原核心快捷键；与默认键冲突的片段快捷键会被解除（片段仍可用菜单触发）。"""
        app = self.get_application()
        if app is None:
            return
        self.store.set_meta(snippets.OVERRIDES_KEY, "", wait=True)
        for action, defaults in keymap.ACCELS.items():
            app.set_accels_for_action(action, defaults)
        changed = False
        for snippet in self.snippets:
            if snippet.accel and self.accel_owner(snippet.accel, exclude=snippet.id):
                snippet.accel = ""
                changed = True
        if changed:
            self.save_snippets()
        else:
            self._rebuild_snippet_actions()

    def manage_snippets(self) -> None:
        from .snippets_ui import SnippetsDialog

        dialog = SnippetsDialog(self)
        dialog.connect("closed", lambda *_: setattr(self, "_snippets_dialog", None))
        dialog.present(self)
        self._snippets_dialog = dialog

    def _on_snippet_activate(self, _action, _param, snippet_id: str) -> None:
        self.insert_snippet_by_id(snippet_id)

    def insert_snippet_by_id(self, snippet_id: str) -> None:
        page = self._current_page()
        snippet = next((s for s in self.snippets if s.id == snippet_id), None)
        if page is None or snippet is None:
            return
        if not page.view.has_focus():
            # 焦点在搜索框 / 侧栏时不插入，避免“按了快捷键却不知道写进哪里”
            self.show_status("片段只在编辑区内插入：先点一下正文")
            return
        page.insert_snippet(snippet.template)

    # ================================================================== 标签页

    def _current_page(self) -> EditorPage | None:
        tab = self.tabview.get_selected_page()
        return tab.get_child() if tab is not None else None

    @property
    def outline_panel(self):
        """当前标签的页内大纲栏视图（兼容单数访问入口）。"""
        page = self._current_page()
        return page.outline_panel if page is not None else None

    @property
    def outline_frame(self):
        page = self._current_page()
        return page.outline_frame if page is not None else None

    @property
    def _outline_collapsed(self) -> set[tuple]:
        """当前标签的折叠集合（折叠态按标签独立）。"""
        page = self._current_page()
        return page._outline_collapsed if page is not None else self._fallback_collapsed

    @_outline_collapsed.setter
    def _outline_collapsed(self, value: set[tuple]) -> None:
        page = self._current_page()
        if page is not None:
            page._outline_collapsed = set(value)
        else:
            self._fallback_collapsed = set(value)

    def _configure_page_for_source(self, page: EditorPage) -> None:
        """已关联本机文件的文档：按扩展名设置语法高亮与预览 base_uri。"""
        linked = self.store.source_path_of(page.doc_id)
        if linked:
            page.set_language_for_path(linked)
            page.set_base_uri(linked)

    def add_tab(self, doc: Document, *, activate: bool = True) -> EditorPage:
        page = EditorPage(window=self)
        page.set_outline_visible(self.outline_toggle.get_active(), animate=False)
        page.load_document(doc.id, doc.title, doc.format, doc.content, doc.revision)
        self._configure_page_for_source(page)
        page.set_mode(self._doc_mode_of(doc.id), initial=True)
        page.set_scheme(Adw.StyleManager.get_default().get_dark())
        page.set_writing_width(self._writing_pct())
        self._apply_typewriter_state(page)
        self._apply_wrap_state(page)
        self._apply_scroll_sync_state(page)
        self._apply_code_block_wrap_state(page)
        self._restore_cursor(page)
        page.connect("edited", self._on_page_edited, page)
        page.connect("stats-changed", self._on_page_stats, page)
        page.connect("cursor-moved", self._on_page_cursor, page)
        page.connect("selection-changed", self._on_page_selection, page)
        page.preview.connect("fold-changed", self._on_preview_fold_changed, page)
        page.connect("request-toast", self._on_page_request_toast, page)
        page.buffer.connect("notify::can-undo", self._on_undo_state_changed, page)
        page.buffer.connect("notify::can-redo", self._on_undo_state_changed, page)
        self._pages[doc.id] = page

        tab = self.tabview.append(page)
        tab.set_title(doc.title or "未命名")
        tab.set_tooltip(doc.title or "未命名")
        tab.set_icon(Gio.ThemedIcon.new(FORMAT_ICON.get(doc.format, "text-x-generic-symbolic")))
        page.tab = tab

        if activate:
            self.tabview.set_selected_page(tab)
        self._schedule_sidebar_refresh()
        return page

    def new_tab(self, fmt: str = "txt", activate: bool = True) -> EditorPage:
        doc = self.store.create_document(fmt)
        return self.add_tab(doc, activate=activate)

    def close_current_tab(self) -> None:
        tab = self.tabview.get_selected_page()
        if tab is not None:
            self.tabview.close_page(tab)

    def _on_close_page(self, _view, tab) -> bool:
        """关闭标签 = 关闭视图；先确保内容已持久化，再把文档标记为已关闭。"""
        page = tab.get_child()
        if page is None:
            return False
        self._cancel_timer(page.doc_id)
        if self.store.get(page.doc_id) is None:
            # 文档已被永久删除：不再回写，避免"文档不存在"的错误提示
            self._pages.pop(page.doc_id, None)
            self._disk_baselines.pop(page.doc_id, None)
            self._schedule_sidebar_refresh()
            return False
        self._save_page(page, wait=True)
        self._save_cursor(page)
        self.store.set_state(page.doc_id, "closed")
        self._pages.pop(page.doc_id, None)
        self._disk_baselines.pop(page.doc_id, None)
        self._schedule_sidebar_refresh()
        GLib.idle_add(lambda *_: (self._persist_order(), False)[1] if not self._closing else False)
        # 关闭后若没有标签，补一个空白标签，保持“打开即可输入”的体验
        if self.tabview.get_n_pages() <= 1:
            GLib.idle_add(self._ensure_tab_after_close, tab)
        return False

    def _ensure_tab_after_close(self, closing_tab) -> bool:
        if self.tabview.get_n_pages() == 0:
            self.new_tab()
        return False

    def ensure_placeholder_tab(self) -> None:
        """没有任何标签时补一个空白标签，保证「打开即可输入」。

        首次启动带文件（文件管理器关联打开）时，do_open 会自己建标签，
        此时不该再塞一个空白标签进去，所以这个兜底由调用方在打开之后再决定。
        """
        if self.tabview.get_n_pages() == 0:
            self.new_tab()

    def _on_selected_page(self, _view, _param) -> None:
        tab = self.tabview.get_selected_page()
        if tab is None:
            return
        page = tab.get_child()
        if page is not None:
            previous = getattr(self, "_active_doc_id", None)
            if previous and previous != page.doc_id:
                self._save_cursor(self._pages.get(previous))
            self._active_doc_id = page.doc_id
            self.store.set_meta("active_doc", page.doc_id)
            # 切换标签：窗口模式跟随该文档自己的模式（各页模式独立）
            if page.mode != self.mode:
                self.mode = page.mode
                for name, button in self._mode_buttons.items():
                    blocked = button.handler_block_by_func(self._on_mode_toggled)
                    button.set_active(name == page.mode)
                    button.handler_unblock_by_func(self._on_mode_toggled)
            self._update_stats(page)
            self._update_format_button(page)
            self._sync_undo_buttons(page)
            self._refresh_annotations_panel(page)
            self.save_label.set_tooltip_text(
                self.store.source_path_of(page.doc_id) or None
            )
            # 未选中的标签页不再需要预览进程：进入倒计时；选中的恢复/重建
            for index in range(self.tabview.get_n_pages()):
                other = self.tabview.get_nth_page(index).get_child()
                if other is None:
                    continue
                if other is page:
                    other.preview.keep_alive()
                else:
                    other.preview.schedule_release()
            page.view.grab_focus()
        self._outline_sig = None
        self._schedule_outline_refresh(80)

    def goto_tab(self, index: int) -> None:
        pages = self.tabview.get_n_pages()
        if 0 <= index < pages:
            self.tabview.set_selected_page(self.tabview.get_nth_page(index))

    def step_tab(self, delta: int) -> None:
        n = self.tabview.get_n_pages()
        if n == 0:
            return
        current = self.tabview.get_page_position(self.tabview.get_selected_page())
        self.goto_tab((current + delta) % n)

    def _persist_order(self) -> None:
        ids = []
        for i in range(self.tabview.get_n_pages()):
            page = self.tabview.get_nth_page(i).get_child()
            if page is not None:
                ids.append(page.doc_id)
        self.store.reorder(ids)

    def rename_current(self) -> None:
        page = self._current_page()
        if page is None:
            return
        entry = Gtk.Entry(text=page.title, activates_default=True)
        dialog = Adw.AlertDialog(body="为标签页设置一个名称", heading="重命名")
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "取消")
        dialog.add_response("ok", "确定")
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("ok")
        dialog.connect("response", self._on_rename_response, page, entry)
        dialog.present(self)

    def _on_rename_response(self, dialog, response, page, entry) -> None:
        if response != "ok":
            return
        title = entry.get_text().strip() or "未命名"
        page.title = title
        page.tab.set_title(title)
        self.store.rename(page.doc_id, title)
        self._save_page(page, wait=False)
        self._rebuild_recent_menu()
        self._schedule_sidebar_refresh()

    # ================================================================== 保存

    def _on_page_request_toast(self, _page, text: str, _page_data) -> None:
        """编辑器工具的 toast 提示通道（如「已在选区内替换 N 处」）。"""
        self.show_status(text, 4)

    # ------------------------------------------------------------------ 标签页右键菜单（修订四十二）

    def _on_tabbar_click(self, _gesture: Gtk.GestureClick, n_press: int,
                         x: float, y: float) -> None:
        """双击标签页 → 对应文档滚动回顶部（单击第一下已选中该页）。"""
        if n_press != 2:
            return

        def _tabs(node):
            for child in list(node.observe_children()):
                if type(child).__name__ == "AdwTab":
                    yield child
                elif isinstance(child, Gtk.Widget):
                    yield from _tabs(child)

        tabs = list(_tabs(self.tabbar))
        if tabs:
            # 仅响应落在标签页本体上的双击，避开标签栏空白与新建/滚动按钮
            inside = False
            for tab in tabs:
                ok, rect = Gtk.Widget.compute_bounds(tab, self.tabbar)
                if ok and (rect.origin.x <= x <= rect.origin.x + rect.size.width
                           and rect.origin.y <= y <= rect.origin.y + rect.size.height):
                    inside = True
                    break
            if not inside:
                return
        page = self._current_page()
        if page is not None:
            page.scroll_to_top()
            page.view.grab_focus()

    def _on_tab_menu_setup(self, _view: Adw.TabView, page: Adw.TabPage | None) -> None:
        """右键菜单打开时记录目标页，并按是否关联本机文件启用/禁用复制与重载项。"""
        self._tab_menu_page = page
        if page is None:
            self._act_tab_copy_dir.set_enabled(False)
            self._act_tab_copy_full.set_enabled(False)
            self._act_tab_reload.set_enabled(False)
            return
        child = page.get_child()
        linked = self.store.source_path_of(getattr(child, "doc_id", "") or "")
        has = bool(linked)
        self._act_tab_copy_dir.set_enabled(has)
        self._act_tab_copy_full.set_enabled(has)
        self._act_tab_reload.set_enabled(has)

    def _copy_tab_path(self, *, full: bool) -> None:
        page = self._tab_menu_page
        if page is None:
            return
        child = page.get_child()
        linked = self.store.source_path_of(getattr(child, "doc_id", "") or "")
        if not linked:
            return
        path = Path(linked)
        text = str(path) if full else str(path.parent)
        set_clipboard_utf8(text)
        label = "完整路径" if full else "目录路径"
        self.show_status(f"已复制{label}：{text}", 4)

    # ---- 重新加载本地文件（右键菜单项，磁盘内容为准）

    def _reload_tab_file(self) -> None:
        """右键菜单入口：重读目标标签关联的磁盘文件。"""
        page = self._tab_menu_page.get_child() if self._tab_menu_page else None
        if page is not None:
            self._reload_page_file(page)

    def _reload_page_file(self, page: EditorPage) -> None:
        """从磁盘重读关联文件并整篇替换。

        「无改动」判定不用「编辑器 vs 库内容」：自动保存防抖仅 300ms，
        编辑过的内容大概率已刷进库，两者相等不代表无用户改动。改为对照
        「载入时磁盘基线」（_disk_baselines：打开 / Ctrl+S 写回 / 上次
        重载时刷新）；基线缺失（如从侧栏重开的文档）退化为对照当前磁盘
        内容——不一致就确认，宁可多问不静默丢内容。
        基线一致 → 静默刷新；不一致 → 确认后以磁盘为准丢弃。
        """
        doc_id = getattr(page, "doc_id", "") or ""
        linked = self.store.source_path_of(doc_id)
        if not linked:
            return
        try:
            text, spec = _read_text_file(Path(linked))
        except (OSError, ValueError) as exc:
            self.show_status(f"无法重新加载 {Path(linked).name}：{exc}", 5)
            return
        self._set_doc_encoding(doc_id, spec)
        baseline = self._disk_baselines.get(doc_id)
        unchanged = page.snapshot_text() == (
            baseline if baseline is not None else text
        )
        if unchanged:
            self._apply_reloaded_text(page, text)
        else:
            self._confirm_reload(page, text, linked)

    def _confirm_reload(self, page: EditorPage, text: str, source: str) -> None:
        dialog = Adw.AlertDialog(
            heading="重新加载本地文件？",
            body=(
                f"「{Path(source).name}」与此标签当前内容不一致，"
                "重新加载将以磁盘文件为准，丢弃该标签未写回磁盘的修改。"
            ),
        )
        dialog.add_response("cancel", "取消")
        dialog.set_default_response("cancel")
        dialog.add_response("reload", "重新加载")
        dialog.set_response_appearance("reload", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", self._on_reload_response, page, text)
        self._reload_dialog = dialog  # 持引用防 GC（Adw.Dialog 无强引用可能被回收）
        dialog.present(self)

    def _on_reload_response(self, dialog, response, page: EditorPage, text: str) -> None:
        if response != "reload":
            return
        if self._pages.get(page.doc_id) is not page:
            return  # 确认期间标签已被关闭
        self._apply_reloaded_text(page, text)

    def _apply_reloaded_text(self, page: EditorPage, text: str, *, announce: bool = True) -> None:
        """以磁盘内容整篇替换（可撤销），随后落库并刷新磁盘基线。"""
        self._replace_page_text(page, text)
        page.dirty = False
        page.revision += 1
        self._disk_baselines[page.doc_id] = text
        self._save_page(page, wait=False)
        if announce:
            self.show_status("已重新加载本地文件", 4)

    def _on_page_edited(self, _page, page) -> None:
        self._cancel_timer(page.doc_id)
        source = GLib.timeout_add(AUTOSAVE_DELAY_MS, self._autosave_tick, page)
        self._timers[page.doc_id] = source
        self._set_save_ui("saving", "自动保存中…")
        if page is self._current_page():
            self._schedule_outline_refresh()

    def _cancel_timer(self, doc_id: str) -> None:
        source = self._timers.pop(doc_id, None)
        if source is not None:
            GLib.source_remove(source)

    def _autosave_tick(self, page) -> bool:
        self._timers.pop(page.doc_id, None)
        if page.doc_id in self._pages:
            self._save_page(page)
            # 顺带记录光标：进程被强杀时也能回到接近原来的位置（不阻塞 UI）
            self._save_cursor(page, wait=False)
        return False

    def _build_snapshot(self, page: EditorPage) -> Document:
        base = self.store.get(page.doc_id)
        if base is None:
            raise RuntimeError(f"文档不存在：{page.doc_id}")
        return replace(
            base,
            content=page.snapshot_text(),
            title=page.title,
            format=page.format,
            revision=base.revision + 1,
        )

    def _save_page(self, page: EditorPage, *, wait: bool = False) -> None:
        try:
            doc = self._build_snapshot(page)
        except RuntimeError as exc:
            self._set_save_ui("error", str(exc))
            return
        page.revision = doc.revision
        self.store.submit_save(doc, wait=wait)

    def save_active_now(self) -> None:
        page = self._current_page()
        if page is not None:
            self._save_page(page, wait=True)

    # ---- 编辑进度（光标行号，重新打开后回到原位）

    @staticmethod
    def _cursor_key(doc_id: str) -> str:
        return f"cursor:{doc_id}"

    @staticmethod
    def _mode_key(doc_id: str) -> str:
        """每文档模式持久化 key：重开应用恢复该文档关闭时的模式。"""
        return f"mode:{doc_id}"

    def _doc_mode_of(self, doc_id: str) -> str:
        """打开/恢复文档时的初始视图：1.18.50 起一律取全局默认打开模式。

        旧版按 `mode:<doc_id>` 逐文档记忆，与「默认打开模式全局生效」冲突，
        故不再读取逐文档记忆（保留 _mode_key/_save_doc_mode 以兼容既有 meta）。
        """
        return self._default_open_mode

    def _save_doc_mode(self, page: EditorPage | None) -> None:
        if page is None or not page.doc_id:
            return
        self.store.set_meta(self._mode_key(page.doc_id), page.mode)

    def _save_cursor(self, page: EditorPage | None, *, wait: bool = True) -> None:
        if page is None or not page.doc_id:
            return
        line, column = page.cursor_position()
        self.store.set_meta(self._cursor_key(page.doc_id), f"{line}:{column}", wait=wait)

    def _restore_cursor(self, page: EditorPage) -> None:
        raw = self.store.get_meta(self._cursor_key(page.doc_id))
        if not raw:
            return
        line_text, _sep, column_text = raw.partition(":")
        try:
            line = int(line_text)
            column = int(column_text) if column_text else 0
        except ValueError:
            return
        page.place_cursor_at(line, column)

    def _on_save_state(self, state: SaveState) -> None:
        GLib.idle_add(self._on_save_state_main, state)

    def _on_save_state_main(self, state: SaveState) -> bool:
        if self._closing:
            return False
        if state.status == "error":
            self._set_save_ui("error", state.message)
            self.show_status(f"自动保存失败：{state.message}", 0)
        elif state.status == "saved":
            # 刚写入本机文件时，保留文件保存提示，不被自动保存状态覆盖
            if time.time() < self._file_save_banner_until:
                return False
            self._set_save_ui("saved", f"已自动保存 {time.strftime('%H:%M:%S', time.localtime(state.timestamp))}")
            # 内容变化会改变 updated_at，让侧栏「最近」顺序跟上（合并重建，避免每键一刷）
            self._schedule_sidebar_refresh(1200)
        return False

    # ================================================================== 状态栏

    def _on_page_stats(self, _page, page) -> None:
        if self.tabview.get_selected_page() is page.tab:
            self._update_stats(page)

    def _on_page_cursor(self, _page, page) -> None:
        """光标移动：只更新 Ln,Col，字数沿用缓存（避免逐键全文扫描）。"""
        if self.tabview.get_selected_page() is page.tab:
            self._update_cursor(page)

    def _on_page_selection(self, _page, page) -> None:
        """选区变化（1.18.48）：有选区时状态栏字符/词静默显示所选区域。"""
        if self.tabview.get_selected_page() is page.tab:
            self._update_cursor(page)

    def _update_stats(self, page: EditorPage) -> None:
        chars, words = page.stats()
        self._stats_cache = (chars, words)
        self._sync_fold_button(page)
        self._update_cursor(page)

    def _preview_visible(self) -> bool:
        """预览面板当前是否可见（预览模式或分屏模式）。"""
        return self.mode in (MODE_PREVIEW, MODE_SPLIT)

    def _on_preview_fold_changed(self, _preview, page) -> None:
        if self.tabview.get_selected_page() is page.tab:
            self._sync_fold_button(page)

    def _sync_fold_button(self, page: EditorPage | None = None) -> None:
        page = page if page is not None else self._current_page()
        if page is None:
            folded = False
        elif self._preview_visible():
            # 预览可见时优先反映预览折叠态（1.18.49）
            folded = page.preview.has_folds()
        else:
            folded = page._folding.has_folds()
        self.fold_button.set_label("展开" if folded else "折叠")

    def _fold_all(self) -> None:
        page = self._current_page()
        if page is None:
            return
        if self._preview_visible():
            page.preview.fold_all(True)
            self._sync_fold_button(page)
            return
        n = page._folding.fold_all()
        self._sync_fold_button(page)
        if n == 0:
            self.show_status("当前文档没有可折叠的段落或代码块", 3)

    def _unfold_all(self) -> None:
        page = self._current_page()
        if page is None:
            return
        if self._preview_visible():
            page.preview.fold_all(False)
        else:
            page._folding.unfold_all()
        self._sync_fold_button(page)

    def toggle_fold_all(self) -> None:
        """状态栏按钮：有折叠则全部展开，否则全部折叠。"""
        page = self._current_page()
        if page is None:
            return
        folded = (page.preview.has_folds() if self._preview_visible()
                  else page._folding.has_folds())
        if folded:
            self._unfold_all()
        else:
            self._fold_all()

    def _update_cursor(self, page: EditorPage) -> None:
        line, col = page.cursor_line_col()
        sel = page.selection_stats()
        chars, words = sel if sel is not None else self._stats_cache
        self.stats_label.set_text(f"Ln {line}, Col {col} · 字符 {chars} · 词 {words}")

    def _update_format_button(self, page: EditorPage) -> None:
        self.format_button.set_label(page.format.upper())

    def _set_save_ui(self, status: str, message: str) -> None:
        icons = {
            "saved": "object-select-symbolic",
            "saving": "view-refresh-symbolic",
            "error": "dialog-error-symbolic",
        }
        self.save_icon.set_from_icon_name(icons.get(status, "object-select-symbolic"))
        self.save_label.set_text(message)
        self.save_icon.set_css_classes(["dim-label"] if status != "error" else ["error"])

    # ================================================================== 模式

    def _on_mode_toggled(self, button, mode: str) -> None:
        if button.get_active():
            self.set_mode(mode)
        elif mode == self.mode:
            # 点击已激活的模式按钮：GTK 会把 ToggleButton 置回未选中态，
            # 三个按钮全部熄灭（当前模式灰底消失）。当前模式必须恒选中，
            # block 回调后立即恢复 active，避免再次触发 set_mode。
            button.handler_block_by_func(self._on_mode_toggled)
            button.set_active(True)
            button.handler_unblock_by_func(self._on_mode_toggled)

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        for name, button in self._mode_buttons.items():
            handler_blocked = button.handler_block_by_func(self._on_mode_toggled)
            button.set_active(name == mode)
            button.handler_unblock_by_func(self._on_mode_toggled)
        self.store.set_meta("view_mode", mode)
        page = self._current_page()
        if page is not None:
            page.set_mode(mode)
            page.view.grab_focus()
            self._save_doc_mode(page)
        self._sync_fold_button(page)

    def toggle_source_preview(self) -> None:
        self.set_mode(MODE_PREVIEW if self.mode != MODE_PREVIEW else MODE_SOURCE)

    def set_default_open_mode(self, mode: str) -> None:
        """设置全局默认打开模式（源码 / 分屏 / 预览），即时对所有标签生效并持久化。

        - 保存 `default_open_mode` 到 meta，跨重启生效；
        - 同步 self.mode 与三个模式按钮的激活态；
        - 对所有已打开标签逐一 set_mode，并让当前页获得焦点（与手动切模式一致）；
        - 后续新建/打开/恢复的文档经 _doc_mode_of 取此模式。
        """
        if mode not in (MODE_SOURCE, MODE_SPLIT, MODE_PREVIEW):
            mode = MODE_SOURCE
        self._default_open_mode = mode
        self.store.set_meta("default_open_mode", mode, wait=True)
        for name, button in self._mode_buttons.items():
            handler_blocked = button.handler_block_by_func(self._on_mode_toggled)
            button.set_active(name == mode)
            button.handler_unblock_by_func(self._on_mode_toggled)
        for page in self._pages.values():
            page.set_mode(mode)
            self._save_doc_mode(page)
        self.mode = mode
        mode_action = self.lookup_action("view-mode")
        if mode_action is not None:
            mode_action.set_state(GLib.Variant.new_string(mode))
        current = self._current_page()
        if current is not None:
            current.view.grab_focus()
        self._sync_fold_button(current)

    # ---- 写作模式

    def _on_writing_mode(self, action, value) -> None:
        text = value.get_string()
        action.set_state(GLib.Variant.new_string(text if text in WRITING_CYCLE else "off"))
        self.set_writing_mode(text)

    def set_writing_mode(self, text: str, *, persist: bool = True) -> None:
        if text not in WRITING_CYCLE:
            text = "off"
        self._writing_mode = text
        pct = 0 if text == "off" else int(text)
        for page in self._pages.values():
            page.set_writing_width(pct)
        if self._writing_action is not None:
            self._writing_action.set_state(GLib.Variant.new_string(text))
        if persist:
            self.store.set_meta("writing_width", text)

    def cycle_writing_mode(self) -> None:
        try:
            index = WRITING_CYCLE.index(self._writing_mode)
        except ValueError:
            index = 0
        self.set_writing_mode(WRITING_CYCLE[(index + 1) % len(WRITING_CYCLE)])

    def _writing_pct(self) -> int:
        return 0 if self._writing_mode == "off" else int(self._writing_mode)

    # ---- 打字机模式

    def _on_typewriter_mode(self, _action, _value) -> None:
        self.set_typewriter(not self._typewriter())

    def _typewriter(self) -> bool:
        return self._typewriter_action.get_state().get_boolean()

    def set_typewriter(self, on: bool, *, persist: bool = True) -> None:
        """开关打字机模式：应用到所有标签页并持久化（与写作模式同一接线方式）。"""
        self._typewriter_action.set_state(GLib.Variant.new_boolean(bool(on)))
        for page in self._pages.values():
            page.set_typewriter(bool(on))
        if persist:
            # 开关切换频率极低，阻塞落盘换取重启后状态确定
            self.store.set_meta("typewriter", "1" if on else "0", wait=True)

    # ---- 自动换行

    def _on_wrap_mode(self, _action, _value) -> None:
        self.set_wrap(not self._wrap_on())

    def _wrap_on(self) -> bool:
        return self._wrap_action.get_state().get_boolean()

    def set_wrap(self, on: bool, *, persist: bool = True) -> None:
        """开关自动换行：应用到所有标签页并持久化（与打字机模式同一接线方式）。

        开 = Gtk.WrapMode.WORD_CHAR（词边界优先，放不下的长串在字符处折行）；
        关 = Gtk.WrapMode.NONE（长行横向滚动）。
        """
        self._wrap_action.set_state(GLib.Variant.new_boolean(bool(on)))
        self._apply_wrap_to_pages()
        button = getattr(self, "wrap_button", None)
        if button is not None and button.get_active() != bool(on):
            button.set_active(bool(on))
        if persist:
            # 开关切换频率极低，阻塞落盘换取重启后状态确定
            self.store.set_meta("word_wrap", "1" if on else "0", wait=True)

    def _apply_wrap_to_pages(self) -> None:
        """把当前换行开关状态套到所有已开标签页（动作未就绪时静默跳过）。"""
        action = getattr(self, "_wrap_action", None)
        if action is None:
            return
        mode = Gtk.WrapMode.WORD_CHAR if action.get_state().get_boolean() else Gtk.WrapMode.NONE
        for page in self._pages.values():
            page.view.set_wrap_mode(mode)

    def _apply_wrap_state(self, page: EditorPage) -> None:
        """新建 / 恢复标签页时套用全局换行状态（EditorPage 默认即为 WORD_CHAR）。"""
        action = getattr(self, "_wrap_action", None)
        if action is None:
            return
        page.view.set_wrap_mode(
            Gtk.WrapMode.WORD_CHAR if action.get_state().get_boolean() else Gtk.WrapMode.NONE
        )

    def _on_wrap_button(self, button) -> None:
        """状态栏「换行」按钮 → 动作（避免按钮与动作互相回写造成循环）。"""
        action = getattr(self, "_wrap_action", None)
        if action is None:
            return
        if button.get_active() != action.get_state().get_boolean():
            self.set_wrap(button.get_active())

    # ---- 分屏滚动同步开关

    def _on_sync_mode(self, _action, _value) -> None:
        self.set_scroll_sync(not self._scroll_sync_on())

    def _scroll_sync_on(self) -> bool:
        return self._sync_action.get_state().get_boolean()

    def set_scroll_sync(self, on: bool, *, persist: bool = True) -> None:
        """开关分屏滚动同步：应用到所有标签页并持久化（含光标跟随）。"""
        self._sync_action.set_state(GLib.Variant.new_boolean(bool(on)))
        self._apply_scroll_sync_to_pages()
        button = getattr(self, "scroll_sync_button", None)
        if button is not None and button.get_active() != bool(on):
            button.set_active(bool(on))
        if persist:
            self.store.set_meta("scroll_sync", "1" if on else "0", wait=True)

    def _apply_scroll_sync_to_pages(self) -> None:
        action = getattr(self, "_sync_action", None)
        if action is None:
            return
        on = action.get_state().get_boolean()
        for page in self._pages.values():
            page.set_scroll_sync(on)

    def _apply_scroll_sync_state(self, page: EditorPage) -> None:
        """新建 / 恢复标签页时套用全局滚动同步状态。"""
        action = getattr(self, "_sync_action", None)
        if action is None:
            return
        page.set_scroll_sync(action.get_state().get_boolean())

    # ---- 代码块自动换行（1.18.43，设置「编辑与滚动」）

    def set_code_block_wrap(self, on: bool, *, persist: bool = True) -> None:
        """开关代码块自动换行：应用到所有标签页预览并持久化。"""
        self._code_block_wrap = bool(on)
        for page in self._pages.values():
            page.set_code_block_wrap(self._code_block_wrap)
        if persist:
            self.store.set_meta("code_block_wrap", "1" if on else "0", wait=True)

    def _apply_code_block_wrap_state(self, page: EditorPage) -> None:
        """新建 / 恢复标签页时套用全局代码块自动换行状态。"""
        page.set_code_block_wrap(getattr(self, "_code_block_wrap", False))

    def _on_sync_button(self, button) -> None:
        """状态栏「同步」按钮 → 动作（避免按钮与动作互相回写造成循环）。"""
        action = getattr(self, "_sync_action", None)
        if action is None:
            return
        if button.get_active() != action.get_state().get_boolean():
            self.set_scroll_sync(button.get_active())

    # ---- 行遮罩 / 光标行位置

    def _on_paragraph_dim(self, _action, _value) -> None:
        self.set_paragraph_dim(not self._paragraph_dim())

    def _paragraph_dim(self) -> bool:
        return self._dim_action.get_state().get_boolean()

    def set_paragraph_dim(self, on: bool, *, persist: bool = True) -> None:
        """开关行遮罩：应用到所有标签页并持久化。"""
        self._dim_action.set_state(GLib.Variant.new_boolean(bool(on)))
        for page in self._pages.values():
            page.set_paragraph_dim(bool(on))
        if persist:
            self.store.set_meta("paragraph_dim", "1" if on else "0", wait=True)

    # ---- 当前行高亮 ----

    def _on_highlight_line(self, _action, _value) -> None:
        self.set_highlight_current_line(not self._highlight_line())

    def _highlight_line(self) -> bool:
        return self._highlight_action.get_state().get_boolean()

    def set_highlight_current_line(self, on: bool, *, persist: bool = True) -> None:
        """开关当前行高亮：应用到所有标签页并持久化（默认开）。"""
        self._highlight_action.set_state(GLib.Variant.new_boolean(bool(on)))
        for page in self._pages.values():
            page.set_highlight_current_line(bool(on))
        if persist:
            self.store.set_meta("highlight_current_line", "1" if on else "0", wait=True)

    def _on_typewriter_align(self, _action, value) -> None:
        self.set_typewriter_align(value.get_string())

    def set_typewriter_align(self, pct: str, *, persist: bool = True) -> None:
        """设置光标行在视口的目标位置（百分比字符串）。"""
        if pct not in TYPEWRITER_ALIGNS:
            pct = "33"
        self._align_action.set_state(GLib.Variant.new_string(pct))
        try:
            n = int(pct)
        except ValueError:
            n = 33
        for page in self._pages.values():
            page.set_typewriter_align(n)
        if persist:
            self.store.set_meta("typewriter_align", pct, wait=True)

    def _apply_typewriter_state(self, page: EditorPage) -> None:
        """建页时一次性应用打字机三项状态与当前行高亮（跟随 / 位置 / 遮罩 / 高亮）。"""
        page.set_typewriter(self._typewriter())
        page.set_typewriter_align(int(self._align_action.get_state().get_string()))
        page.set_paragraph_dim(self._paragraph_dim())
        page.set_highlight_current_line(self._highlight_line())

    def _on_theme_changed(self, manager, _param) -> None:
        dark = manager.get_dark()
        if dark:
            self.add_css_class("dark")
        else:
            self.remove_css_class("dark")
        for page in self._pages.values():
            page.set_scheme(dark)
        for mode, image in getattr(self, "_mode_icons", {}).items():
            texture = _mode_icon_texture(_MODE_ICON_FILES[mode], dark)
            if texture is not None:
                image.set_from_paintable(texture)
        if getattr(self, "theme_button", None) is not None:
            self._update_theme_button()

    # ---- 日间 / 夜间主题

    def _apply_color_scheme(self, scheme: str, *, persist: bool = True) -> None:
        mapping = {
            "light": Adw.ColorScheme.FORCE_LIGHT,
            "dark": Adw.ColorScheme.FORCE_DARK,
            "default": Adw.ColorScheme.DEFAULT,
        }
        key = scheme if scheme in mapping else "default"
        self._color_scheme = key
        manager = Adw.StyleManager.get_default()
        manager.set_color_scheme(mapping[key])
        # 同步 CSS 明暗类，供两栏无缝配色按主题切换
        if manager.get_dark():
            self.add_css_class("dark")
        else:
            self.remove_css_class("dark")
        if persist:
            self.store.set_meta("color_scheme", key, wait=True)
        if getattr(self, "theme_button", None) is not None:
            self._update_theme_button()

    def _on_md_toolbar_toggled(self, btn: Gtk.ToggleButton) -> None:
        """标题栏开关 → 第二行工具栏显隐；状态持久化（重启沿用）。"""
        active = btn.get_active()
        self.md_row.set_visible(active)
        self.md_row_scroll.set_visible(active)
        self.store.set_meta("md_toolbar_visible", "1" if active else "0", wait=True)
        # 动作状态与按钮保持一致（Ctrl+G 取反的另一条路径经 set_active 进来）
        if getattr(self, "_md_action", None) is not None:
            self._md_action.set_state(GLib.Variant.new_boolean(active))

    def _on_md_toolbar_action(self, action, _value) -> None:
        """Ctrl+G / 命令菜单开关：stateful bool 动作 → 取反并经按钮落地。"""
        on = not action.get_state().get_boolean()
        if self.md_toggle.get_active() != on:
            self.md_toggle.set_active(on)
        else:  # 按钮态已一致（set_active 不会发 toggled）：直接回写状态
            action.set_state(GLib.Variant.new_boolean(on))

    def _on_md_toolbar_button(self, _btn: Gtk.Button, kind: str) -> None:
        # 撤销/重做走窗口级动作，其余对当前页执行格式化；焦点还给编辑器
        # （保住选区、连续操作体验）
        if kind in ("undo", "redo"):
            self.undo_current(redo=(kind == "redo"))
            return
        page = self._current_page()
        if page is not None:
            page.md_format(kind)
            page.view.grab_focus()

    def _update_theme_button(self) -> None:
        dark = Adw.StyleManager.get_default().get_dark()
        self.theme_button.set_icon_name(
            "display-brightness-symbolic" if dark else "weather-clear-night-symbolic"
        )
        self.theme_button.set_tooltip_text("切换到日间主题" if dark else "切换到夜间主题")

    def toggle_theme(self) -> None:
        """在日间与夜间之间切换；结果写入 meta，下次启动沿用。"""
        dark = Adw.StyleManager.get_default().get_dark()
        self._apply_color_scheme("light" if dark else "dark")

    # ================================================================== 侧边栏

    def _on_sidebar_toggled(self, button) -> None:
        self.set_sidebar_visible(
            button.get_active(), persist=not self._suppress_sidebar_persist
        )

    # 侧栏停靠位移动画：180ms ease-out，与旧 Revealer 的时长一致。
    _DOCK_ANIM_MS = 180

    def _stop_dock_anim(self) -> None:
        if self._dock_tick_id is not None:
            self.dock.remove_tick_callback(self._dock_tick_id)
            self._dock_tick_id = None
        self._dock_animating = False

    def _on_dock_position(self, paned: Gtk.Paned, _pspec) -> None:
        """用户拖拽分隔条改变宽度时记住目标；动画期的 position 变化忽略。"""
        if self._dock_animating:
            return
        pos = paned.get_position()
        if pos > 0:
            self._dock_target = pos

    def _animate_dock_to(self, target: int, *, from_zero: bool = False) -> None:
        """把 Paned position 缓动到 target；结束回调里收尾 shrink/visible。

        探针实证：shrink_start_child=False 会把 position 钳制在侧栏最小宽度，
        故动画期间临时开 shrink=True（position 可归零、逐帧生效），结束恢复
        False（窗口缩放仍只伸缩正文）。用单调时钟在调用时记起点，避免首帧
        延迟把开场几帧跳掉；帧回调只负责按比例更新 position。
        """
        self._stop_dock_anim()
        end = max(0, int(target))
        # 只有展开才更新记忆宽度；收起的终点 0 绝不能覆盖用户拖拽出的宽度，
        # 否则下次展开目标也是 0，start==end 提前返回且侧栏始终不可见。
        if end > 0:
            self._dock_target = end
        token = self._dock_token = self._dock_token + 1
        if from_zero:
            # 展开从 0 起画；shrink 先开，set_position(0) 才不会被钳制
            self.dock.set_shrink_start_child(True)
            self.dock.set_position(0)
        start = self.dock.get_position()
        if start == end:
            self.dock.set_shrink_start_child(False)
            if end == 0:
                self.sidebar_frame.set_visible(False)
            return
        t0 = GLib.get_monotonic_time()  # 微秒；调用时记起点
        self._dock_animating = True
        self.dock.set_shrink_start_child(True)

        def tick(_widget, clock) -> bool:
            if token != self._dock_token:
                return False  # 被更新一次动画取代
            now = GLib.get_monotonic_time()
            progress = min((now - t0) / 1000.0 / self._DOCK_ANIM_MS, 1.0)
            eased = 1.0 - (1.0 - progress) ** 3
            self.dock.set_position(int(start + (end - start) * eased))
            if progress >= 1.0:
                self.dock.set_position(end)
                self.dock.set_shrink_start_child(False)
                self._dock_tick_id = None
                self._dock_animating = False
                if end == 0:
                    self.sidebar_frame.set_visible(False)
                return False
            return True

        self._dock_tick_id = self.dock.add_tick_callback(tick)

    def set_sidebar_visible(self, visible: bool, *, persist: bool = True,
                            animate: bool = True) -> None:
        """显示/隐藏原生停靠侧栏（Paned start child，真正挤压/释放正文宽度）。

        animate=False 供启动初始化等无需过渡的场景；正常开关走 180ms 位移动画。
        """
        visible = bool(visible)
        self._sidebar_shown = visible
        if visible:
            # 页内大纲与左栏侧栏并存，不再互斥（方案 B 拍板）
            self._schedule_outline_refresh(0)
            # 先显示并从 0 起画，再缓动到目标宽度（记住上次拖拽出的宽度）
            self.sidebar_frame.set_visible(True)
            if animate:
                # 保底：任何路径都不该以 0 为目标展开（0 会让侧栏保持不可见）
                target = self._dock_target if self._dock_target > 0 else 310
                self._animate_dock_to(target, from_zero=True)
            else:
                self._stop_dock_anim()
                self.dock.set_shrink_start_child(False)
                self.dock.set_position(self._dock_target)
        else:
            if animate:
                self._animate_dock_to(0)  # 回调结束时再 set_visible(False)
            else:
                self._stop_dock_anim()
                self.dock.set_shrink_start_child(False)
                self.dock.set_position(0)
                self.sidebar_frame.set_visible(False)
        if persist:
            self.store.set_meta("sidebar_visible", "1" if visible else "0", wait=True)

    def sidebar_visible(self) -> bool:
        return self._sidebar_shown

    def toggle_sidebar(self) -> None:
        self.sidebar_button.set_active(not self.sidebar_button.get_active())

    # ---- 页内大纲栏（方案 B：常驻编辑器右侧 / 三模式全显 / 宽度全局统一）----

    def _on_outline_toggled(self, button) -> None:
        self.set_outline_visible(
            button.get_active(), persist=not self._suppress_outline_persist
        )
        # 栏隐藏时同步熄灭批注图标；显示时按当前页签恢复批注图标态
        self._sync_annotation_toggle()

    def set_outline_visible(self, visible: bool, *, persist: bool = True,
                            animate: bool = True) -> None:
        """显隐所有标签的页内大纲栏；与左栏侧栏独立，不再互斥。

        正常开关走 180ms ease-out 位移动画（与外侧栏同款）；animate=False 供
        启动 / 新标签初始化等无需过渡的场景。
        """
        visible = bool(visible)
        for page in self._pages.values():
            page.set_outline_visible(visible, animate=animate)
        if visible:
            self._schedule_outline_refresh(0)
        if persist:
            self.store.set_meta("inline_outline_visible", "1" if visible else "0", wait=True)

    def outline_visible(self) -> bool:
        page = self._current_page()
        return bool(page is not None and page.outline_visible())

    def toggle_outline(self) -> None:
        self.outline_toggle.set_active(not self.outline_toggle.get_active())

    # ---- 右侧栏页签：大纲 / 批注（1.18.52）----

    def _sync_annotation_toggle(self) -> None:
        """按栏显隐与当前页签同步右上角「文档批注」按钮激活态（不触发回调）。"""
        active = self.outline_toggle.get_active() and self._panel_tab == "annotations"
        if self.annotation_toggle.get_active() != active:
            self._suppress_panel_tab_sync = True
            try:
                self.annotation_toggle.set_active(active)
            finally:
                self._suppress_panel_tab_sync = False

    def set_panel_tab(self, tab: str, *, persist: bool = True) -> None:
        """切换右侧栏「大纲 / 批注」页签，作用于所有标签，持久化偏好。"""
        tab = "annotations" if tab == "annotations" else "outline"
        self._panel_tab = tab
        for page in self._pages.values():
            if page.outline_panel is not None:
                page.outline_panel.set_tab(tab)
        self._sync_annotation_toggle()
        if persist:
            self.store.set_meta("inline_panel_tab", tab)
        self._refresh_annotations_panel()

    def _on_annotation_toggled(self, button) -> None:
        if getattr(self, "_suppress_panel_tab_sync", False):
            return
        if button.get_active():
            # 打开栏（若尚未展开）并切到批注页
            if not self.outline_toggle.get_active():
                self._suppress_outline_persist = True
                try:
                    self.outline_toggle.set_active(True)
                finally:
                    self._suppress_outline_persist = False
                self._sync_annotation_toggle()
            self.set_panel_tab("annotations")
            page = self._current_page()
            if page is not None and page.outline_panel is not None:
                GLib.idle_add(page.outline_panel.annotations_panel.focus_entry)
        else:
            self.set_panel_tab("outline")

    def toggle_annotations(self) -> None:
        """Ctrl+F8：在「批注」与「大纲」页签间切换（并确保栏展开）。"""
        self.annotation_toggle.set_active(self._panel_tab != "annotations")

    # ---- 窗口框体（菜单「其他」：全屏 F11 / 无边框 Ctrl+Alt+B）----

    def toggle_fullscreen(self) -> None:
        """全屏模式：进入 / 退出 GTK 全屏，不改变窗口框体装饰状态。"""
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()

    def _borderless(self) -> bool:
        return (self.store.get_meta("borderless", "0") or "0") == "1"

    def toggle_borderless(self) -> None:
        self.set_borderless(not self._borderless())

    def set_borderless(self, on: bool, *, persist: bool = True) -> None:
        """无边框模式：隐藏 / 显示标题栏（借鉴 Kmlens/ubuntu 语义）。

        本应用的「框体」是布局内的 Adw.HeaderBar（从未 set_titlebar，
        GTK 的 set_decorated 对 CSD 无可见效果），因此无边框 = 隐藏该
        header（连同其上的窗口控制按钮）。隐藏后窗口移动交给系统
        Super 拖拽 / Alt+F7，恢复用 Ctrl+Alt+B。偏好持久化并启动回放。
        """
        on = bool(on)
        self._header.set_visible(not on)
        if persist:
            self.store.set_meta("borderless", "1" if on else "0")

    def hide_outline(self) -> None:
        """收起页内大纲栏但不改写偏好值（Esc 一次性动作专用）。"""
        if not self.outline_visible() and not self.outline_toggle.get_active():
            return
        self._suppress_outline_persist = True
        try:
            self.outline_toggle.set_active(False)
        finally:
            self._suppress_outline_persist = False
        for page in self._pages.values():
            page.set_outline_visible(False)

    def set_outline_width(self, width: int, *, source=None, persist: bool = True) -> None:
        """全局统一页内大纲栏宽度（拖拽任一标签的分隔条同步到全部标签）。"""
        width = max(160, min(520, int(width)))
        if width == self._outline_width:
            return
        self._outline_width = width
        for page in self._pages.values():
            if page is source or page.outline_paned is None:
                continue
            page.set_outline_width(width)
        if persist:
            self.store.set_meta("inline_outline_width", str(width))

    def hide_sidebar(self) -> None:
        """收起侧栏，但不改写偏好值（sidebar_visible 保持原值）。

        自动隐藏属于一次性动作；侧栏启动状态固定为收起，不读取该偏好。
        """
        if not self.sidebar_visible() and not self.sidebar_button.get_active():
            return
        self._suppress_sidebar_persist = True
        try:
            self.sidebar_button.set_active(False)
        finally:
            self._suppress_sidebar_persist = False
        self.set_sidebar_visible(False, persist=False)

    def hide_sidebar_after_pick(self) -> None:
        """侧栏内选中条目（笔记 / 文件 / 文件夹内文档）后的自动收起。"""
        if self.store.get_meta("sidebar_autohide", "1") != "1":
            return
        self.hide_sidebar()

    def show_sidebar_view(self, name: str) -> None:
        if not self.sidebar_button.get_active():
            self.sidebar_button.set_active(True)
        self.sidebar.show_view(name)

    def _schedule_sidebar_refresh(self, delay: int = 250) -> None:
        """侧栏内容变化较频繁（自动保存会改 updated_at），合并成一次重建。"""
        if getattr(self, "sidebar", None) is None:
            return
        source = getattr(self, "_sidebar_timer", None)
        if source is not None:
            GLib.source_remove(source)
        self._sidebar_timer = GLib.timeout_add(delay, self._refresh_sidebar_now)

    def _refresh_sidebar_now(self) -> bool:
        self._sidebar_timer = None
        if getattr(self, "sidebar", None) is None:
            return False
        self.sidebar.refresh()
        return False

    # ---- 文档大纲（Markdown / HTML）

    def _schedule_outline_refresh(self, delay: int = 400) -> None:
        """编辑/切换标签后合并重建大纲，避免每次按键都解析全文。"""
        if getattr(self, "sidebar", None) is None:
            return
        if self._outline_timer is not None:
            GLib.source_remove(self._outline_timer)
        self._outline_timer = GLib.timeout_add(delay, self._refresh_outline_now)

    def _refresh_outline_now(self) -> bool:
        self._outline_timer = None
        if getattr(self, "sidebar", None) is None:
            return False
        self._refresh_annotations_panel()
        page = self._current_page()
        if page is None:
            self._outline_sig = ()
            self._dispatch_outline([], fmt="")
            return False
        fmt = page.format
        if fmt not in OUTLINE_FORMATS:
            if self._outline_sig != ("", fmt):
                self._outline_sig = ("", fmt)
                self._dispatch_outline([], fmt=fmt)
            return False
        headings = headings_for(page.snapshot_text(), fmt)
        sig = (fmt, tuple((h.level, h.text, h.line) for h in headings))
        if sig == self._outline_sig:
            return False
        self._outline_sig = sig
        self._dispatch_outline(headings, fmt=fmt)
        return False

    def _outline_views(self) -> list:
        """当前标签的两处大纲视图：左栏大纲页 + 该标签的页内大纲栏。"""
        views = [self.sidebar]
        page = self._current_page()
        if page is not None and page.outline_panel is not None:
            views.append(page.outline_panel)
        return views

    def _dispatch_outline(self, headings: list, *, fmt: str = "md") -> None:
        """把当前大纲分发给当前标签的两处视图（左栏大纲页 + 页内大纲栏）。

        防抖与签名去重在窗口层做（_schedule_outline_refresh / _outline_sig），
        两个视图只接收同一份结果，不产生重复解析。
        """
        self._outline_headings = list(headings)
        self._outline_fmt = fmt
        for view in self._outline_views():
            view.set_outline(headings, fmt=fmt)

    def _rerender_outline_views(self) -> None:
        """折叠状态变化后同步重绘同一标签的两处大纲视图（共享折叠集合）。"""
        for view in self._outline_views():
            view.set_outline(self._outline_headings, fmt=self._outline_fmt)

    def outline_toggle_node(self, key: tuple) -> None:
        """展开/折叠单个标题节点，同时作用到左栏大纲页与当前页内大纲栏。"""
        if key in self._outline_collapsed:
            self._outline_collapsed.discard(key)
        else:
            self._outline_collapsed.add(key)
        self._rerender_outline_views()

    def outline_collapse_all(self) -> None:
        """全折：所有含子标题的节点折叠，只留顶层标题。"""
        self._outline_collapsed = set(
            collapse_all_keys(build_outline_nodes(self._outline_headings))
        )
        self._rerender_outline_views()

    def outline_expand_all(self) -> None:
        """全展：清空折叠集合，显示全部标题。"""
        self._outline_collapsed.clear()
        self._rerender_outline_views()

    @staticmethod
    def _resolve_heading_line(page, heading) -> int:
        """按标题文本复核行号，避免行号偏移时跳到下一个标题。"""
        text = page.snapshot_text()
        lines = text.splitlines()
        if not lines:
            return 1
        line = max(1, min(int(heading.line), len(lines)))
        target = (heading.text or "").strip()
        if not target:
            return line
        raw = lines[line - 1].strip()
        if raw.startswith("#"):
            raw = raw.lstrip("#").rstrip("#").strip()
        if plain_text(raw).strip() == target:
            return line
        for item in headings_for(text, page.format):
            if item.text.strip() == target:
                return item.line
        return line

    def goto_outline_heading(self, heading) -> None:
        """大纲点击：源码/分屏 → 定位到所点标题行；纯预览 → 滚动到所点标题。"""
        page = self._current_page()
        if page is None or heading is None:
            return
        if self.mode == MODE_PREVIEW:
            if page.format in ("md", "html"):
                page.preview.scroll_to_heading(heading.index, title=heading.text)
            elif page.format in OUTLINE_FORMATS:
                # 代码/数据预览是 Pygments <pre>，无 h1..h6 DOM；按行号比例定位
                total = len(page.snapshot_text().splitlines())
                frac = (heading.line - 1) / max(1, total - 1)
                page.preview.scroll_to_fraction(frac)
            else:
                page.goto_line(self._resolve_heading_line(page, heading))
        else:
            page.goto_line(self._resolve_heading_line(page, heading))

    # ================================================================== 格式

    def _on_set_format(self, _action, value) -> None:
        page = self._current_page()
        if page is None:
            return
        fmt = value.get_string()
        if fmt == page.format:
            return
        page.set_format(fmt)
        page.tab.set_icon(Gio.ThemedIcon.new(FORMAT_ICON.get(fmt, "text-x-generic-symbolic")))
        self._update_format_button(page)
        self._save_page(page, wait=False)
        self._rebuild_recent_menu()
        self._schedule_sidebar_refresh()
        self._outline_sig = None
        self._schedule_outline_refresh(80)

    # ================================================================== 工具：格式化 / 简繁转换

    def _replace_page_text(self, page: EditorPage, text: str) -> None:
        """整篇替换（折叠先全部展开，保证 mark 一致；替换可撤销）。"""
        page._folding.unfold_all()
        page.buffer.begin_user_action()
        start, end = page.buffer.get_bounds()
        page.buffer.delete(start, end)
        page.buffer.insert_at_cursor(text, len(text.encode()))
        page.buffer.end_user_action()

    def _run_tool_async(self, page: EditorPage, label: str, work, on_done) -> None:
        """工作线程执行 → 主线程回调。work(text)->str 抛异常返回提示。"""
        from . import formatter  # noqa: F401  (确保导入失败尽早暴露)

        text = page.snapshot_text()
        self._set_save_ui("saving", f"{label}…")

        def worker():
            result, err = None, None
            try:
                result = work(text)
            except Exception as exc:  # noqa: BLE001
                err = str(exc)
            def done():
                self._set_save_ui("saved", "已保存")
                if err is not None:
                    self.show_status(f"{label}失败：{err}", 0)
                    return False
                if self._pages.get(page.doc_id) is not page:
                    return False  # 页面已关闭
                on_done(page, result)
                return False
            GLib.idle_add(done)

        import threading

        threading.Thread(target=worker, daemon=True).start()

    def _selection_bounds(self, page: EditorPage):
        """当前选区 (start_iter, end_iter)；无选区返回 None。

        GTK4 的 get_selection_bounds：无选区返回空元组，有选区返回 (start, end)
        二元组（布尔返回值不进 PyGObject 结果）。
        """
        sel = page.buffer.get_selection_bounds()
        if len(sel) == 2:
            start, end = sel
        else:
            return None
        if not start.equal(end):
            return start, end
        return None

    def _replace_region(self, page: EditorPage, marks: tuple, text: str) -> None:
        """按标记对定点替换（先展开折叠保证 mark 一致由调用方负责）。

        单一 user action（一步撤销），完成后重新选中替换结果，然后移除标记。
        """
        buf = page.buffer
        m_start, m_end = marks
        buf.begin_user_action()
        s = buf.get_iter_at_mark(m_start)
        e = buf.get_iter_at_mark(m_end)
        if not s.equal(e):
            buf.delete(s, e)
        buf.insert_at_cursor(text, len(text.encode()))
        buf.end_user_action()
        s2 = buf.get_iter_at_mark(m_start)
        e2 = s2.copy()
        e2.forward_chars(len(text))
        buf.select_range(s2, e2)
        buf.delete_mark(m_start)
        buf.delete_mark(m_end)

    def _run_tool_async_region(self, page: EditorPage, label: str, work, on_done) -> None:
        """选区感知的异步工具通道。

        有选区：只把选中文本交给 work()，完成后用左右重力标记对定点替换、
        重新选中结果（其余正文零扰动，撤销只回退这一段）；
        无选区：整篇走 _run_tool_async（on_done 收到 region=None）。
        on_done(page, result, region)，region 非 None 时为 (m_start, m_end)。
        """
        sel = self._selection_bounds(page)
        if sel is None:
            self._run_tool_async(page, label, work, lambda p, r: on_done(p, r, None))
            return

        start, end = sel
        text = start.get_slice(end)
        buf = page.buffer
        # 左重力起标 + 右重力止标：期间缓冲区如有任何插入，区间随文本移动
        m_start = buf.create_mark(None, start, True)
        m_end = buf.create_mark(None, end, False)
        self._set_save_ui("saving", f"{label}…")

        def worker():
            result, err = None, None
            try:
                result = work(text)
            except Exception as exc:  # noqa: BLE001
                err = str(exc)

            def done():
                if self._pages.get(page.doc_id) is not page:
                    return False  # 页面已关闭，缓冲区（含标记）随之销毁
                self._set_save_ui("saved", "已保存")
                if err is not None:
                    buf.delete_mark(m_start)
                    buf.delete_mark(m_end)
                    self.show_status(f"{label}失败：{err}", 0)
                    return False
                page._folding.unfold_all()  # 折叠是物理移除，不展开替换会错位
                on_done(page, result, (m_start, m_end))
                return False

            GLib.idle_add(done)

        import threading

        threading.Thread(target=worker, daemon=True).start()

    # ================================================================== 撤销 / 重做与行操作

    def undo_current(self, *, redo: bool = False) -> None:
        page = self._current_page()
        if page is None:
            return
        if redo:
            if page.buffer.get_property("can-redo"):
                page.buffer.redo()
        elif page.buffer.get_property("can-undo"):
            page.buffer.undo()
        self._sync_undo_buttons(page)
        page.view.grab_focus()

    def _on_undo_state_changed(self, _buffer, _pspec, page) -> None:
        if page is self._current_page():
            self._sync_undo_buttons(page)

    def _sync_undo_buttons(self, page: EditorPage | None = None) -> None:
        page = page if page is not None else self._current_page()
        if page is None:
            self.undo_button.set_sensitive(False)
            self.redo_button.set_sensitive(False)
            return
        can_undo = bool(page.buffer.get_property("can-undo"))
        can_redo = bool(page.buffer.get_property("can-redo"))
        self.undo_button.set_sensitive(can_undo)
        self.redo_button.set_sensitive(can_redo)
        if getattr(self, "md_undo_btn", None) is not None:
            self.md_undo_btn.set_sensitive(can_undo)
            self.md_redo_btn.set_sensitive(can_redo)

    def run_line_op(self, op: str, arg: str = "") -> None:
        """行操作入口：无意义操作给出明确提示，不静默改动。"""
        page = self._current_page()
        if page is None:
            return
        # apply_line_op 改动缓冲区后走 edited 信号 → 自动保存/大纲刷新，无需在此重复
        if page.apply_line_op(op, arg):
            return
        hint = {
            "move-up": "已在第一行，无法上移",
            "move-down": "已在最后一行，无法下移",
            "join": "已是最后一行，无法继续合并",
            "split": "无法继续分割此行",
        }.get(op)
        if op == "sort" and arg not in lineops.SORT_MODES:
            hint = f"未知排序方式：{arg}"
        self.show_status(hint or "内容没有变化", 3)

    # ================================================================== 注释与批注

    def toggle_comment(self) -> None:
        """对当前光标 / 选区所在行切换代码注释（改动走 edited 信号自动保存）。"""
        page = self._current_page()
        if page is None:
            return
        page.apply_comment_toggle()

    @staticmethod
    def _page_lines(page: EditorPage) -> list[str]:
        buf = page.buffer
        raw = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        return raw[:-1].split("\n") if raw.endswith("\n") else raw.split("\n")

    def _annotations_of(self, page: EditorPage) -> list[ann_mod.Annotation]:
        return ann_mod.for_doc(self.store.get_meta(ann_mod.META_KEY), page.doc_id)

    def _save_annotations(self, raw: str) -> None:
        self.store.set_meta(ann_mod.META_KEY, raw, wait=True)

    def open_annotations(self, *, add_focus: bool = False) -> None:
        """命令 / 右键入口：展开右侧栏并切到批注页签，按需要聚焦内嵌输入行。"""
        page = self._current_page()
        if page is None:
            return
        if not self.outline_toggle.get_active():
            self.outline_toggle.set_active(True)
        self.set_panel_tab("annotations")
        self._refresh_annotations_panel(page)
        if add_focus and page.outline_panel is not None:
            GLib.idle_add(page.outline_panel.annotations_panel.focus_entry)

    def _refresh_annotations_panel(self, page: EditorPage | None = None) -> None:
        """按当前正文 relocate 批注行号并刷新当前标签的页内批注栏。"""
        if page is None:
            page = self._current_page()
        if page is None or page.outline_panel is None:
            return
        lines = self._page_lines(page)
        anns = ann_mod.relocate(self._annotations_of(page), lines)
        insert = page.buffer.get_iter_at_mark(page.buffer.get_insert())
        line = insert.get_line()
        panel = page.outline_panel.annotations_panel
        panel.set_annotations(anns)
        panel.set_current_line(line, lines[line] if 0 <= line < len(lines) else "")

    def _on_annotation_add(self, page: EditorPage, line: int, anchor: str, text: str) -> None:
        raw = self.store.get_meta(ann_mod.META_KEY)
        lines = self._page_lines(page)
        anns = ann_mod.relocate(ann_mod.for_doc(raw, page.doc_id), lines)
        anns.append(ann_mod.make(page.doc_id, line, anchor, text))
        cur = raw or "{}"
        for a in anns:
            cur = ann_mod.upsert(cur, a)
        self._save_annotations(cur)
        self._refresh_annotations_panel(page)
        self.show_status(f"已在第 {line + 1} 行添加批注", 3)

    def _on_annotation_edit(self, page: EditorPage, ann_id: str, text: str) -> None:
        raw = self.store.get_meta(ann_mod.META_KEY)
        anns = ann_mod.for_doc(raw, page.doc_id)
        cur = raw or "{}"
        for a in anns:
            if a.id == ann_id:
                a.text = text.strip()
                cur = ann_mod.upsert(cur, a)
        self._save_annotations(cur)
        self._refresh_annotations_panel(page)

    def _on_annotation_delete(self, page: EditorPage, ann_id: str) -> None:
        self._save_annotations(ann_mod.remove(self.store.get_meta(ann_mod.META_KEY), page.doc_id, ann_id))
        self._refresh_annotations_panel(page)
        self.show_status("已删除批注", 2)

    def _on_annotation_jump(self, page: EditorPage, line: int) -> None:
        page.goto_line(line, select_line=True)
        self.show_status(f"跳转到第 {line + 1} 行", 2)

    # ================================================================== 外挂 HEX 编辑器

    def open_hex_editor(self) -> None:
        """命令菜单入口：选择本机任意文件，拉起独立进程 gscratchpad-hex（只读默认）。"""
        dialog = Gtk.FileDialog(title="十六进制打开（独立窗口，只读默认）", modal=True)
        dialog.open(self, None, self._on_hex_file_chosen, None)

    def _on_hex_file_chosen(self, dialog, result, _data) -> None:
        try:
            gfile = dialog.open_finish(result)
        except GLib.Error:
            return
        if gfile is None or not gfile.get_path():
            return
        path = gfile.get_path()
        if not os.path.isfile(path):
            self.show_status("所选不是普通文件", 3)
            return
        # 优先用随主 deb 附带的独立启动器；源码运行时回退到同目录模块
        launcher = Path("/usr/bin/gscratchpad-hex")
        if launcher.is_file():
            cmd = [str(launcher), path]
        else:
            cmd = [sys.executable, "-m", "scratchpad.hex_editor", path]
        try:
            subprocess.Popen(cmd, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            self.show_status(f"无法启动十六进制编辑器：{exc}", 4)
            return
        self.show_status(f"已在独立窗口打开 {Path(path).name}（只读）", 3)

    def format_current_doc(self) -> None:
        page = self._current_page()
        if page is None:
            return
        from . import formatter

        sel = self._selection_bounds(page)
        selected_text = sel[0].get_slice(sel[1]) if sel is not None else None

        kind = None
        linked = self.store.source_path_of(page.doc_id)
        if linked:
            kind = formatter.format_kind_for_ext(Path(linked).suffix)
        if selected_text is not None:
            # 只排版选中代码块：优先按选区内容嗅探语言（块可以是与文档不同的语言），
            # 嗅探不出再回退关联扩展名
            sniffed = formatter.sniff_kind(selected_text)
            if sniffed:
                kind = sniffed
        elif kind is None:
            kind = formatter.sniff_kind(page.snapshot_text())
        if kind is None:
            self.show_status("无法识别可格式化的语言（支持 JSON / XML / HTML / Python / Bash，"
                      "需关联本机文件或内容可自动识别）", 5)
            return

        def work(text):
            return formatter.format_text(text, kind)

        def done(p, result, region):
            if region is None:
                self._replace_page_text(p, result)
            else:
                self._replace_region(p, region, result)
            self._save_page(p)
            self.show_status(f"已按 {kind.upper()} 排版", 4)

        self._run_tool_async_region(page, f"正在排版（{kind.upper()}）", work, done)

    def convert_current_doc(self, mode: str) -> None:
        page = self._current_page()
        if page is None:
            return
        import shutil

        opencc = shutil.which("opencc")
        if not opencc:
            self.show_status("未检测到 opencc，无法转换；请安装：sudo apt install opencc", 0)
            return
        target = "繁体" if mode == "s2t" else "简体"

        def work(text):
            import subprocess

            proc = subprocess.run(
                [opencc, "-c", mode], input=text.encode(), capture_output=True, timeout=60
            )
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.decode(errors="replace").strip()[:120])
            return proc.stdout.decode()

        def done(p, result, region):
            if region is None:
                self._replace_page_text(p, result)
            else:
                self._replace_region(p, region, result)
            self._save_page(p)
            self.show_status(f"已转换为{target}", 4)

        self._run_tool_async_region(page, f"正在转换为{target}", work, done)

    # ================================================================== 管道外部命令

    def open_pipe_dialog(self) -> None:
        """弹出命令输入条：历史预设下拉 + 命令输入框；选区优先，无选区整篇（Q3A）。"""
        from . import pipe

        page = self._current_page()
        if page is None:
            return
        raw = self.store.get_meta("pipe_history", "") or ""
        history = [line for line in raw.split("\n") if line.strip()][:10]
        presets = list(dict.fromkeys(history + list(pipe.PRESET_COMMANDS)))
        entry = Gtk.Entry(
            text=presets[0] if presets else "",
            placeholder_text="如 sort -u / awk '{print $1}' / jq .",
            activates_default=True,
            hexpand=True,
        )
        dropdown = Gtk.DropDown.new(Gtk.StringList.new(presets), None)
        dropdown.set_tooltip_text("历史与常用命令")
        dropdown.connect(
            "notify::selected",
            lambda *_: entry.set_text(
                presets[dropdown.get_selected()]
                if 0 <= dropdown.get_selected() < len(presets)
                else ""
            ),
        )
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.append(entry)
        box.append(dropdown)
        dialog = Adw.AlertDialog(
            heading="管道外部命令",
            body="有选区时处理选中文字，无选区时处理整篇；命令通过 /bin/sh 执行，stdout 回写编辑器。",
        )
        dialog.set_extra_child(box)
        dialog.add_response("cancel", "取消")
        dialog.add_response("ok", "执行")
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("ok")
        dialog.connect("response", self._on_pipe_response, page, entry, presets)
        self._pipe_dialog = dialog
        dialog.present(self)

    def _on_pipe_response(self, dialog, response, page, entry, presets) -> None:
        self._pipe_dialog = None
        if response != "ok":
            return
        cmd = entry.get_text().strip()
        if not cmd:
            self.show_status("管道命令为空", 3)
            return
        merged = list(dict.fromkeys([cmd] + [c for c in presets if c != cmd]))[:10]
        self.store.set_meta("pipe_history", "\n".join(merged), wait=False)
        from . import pipe

        def work(text):
            return pipe.run_pipe(cmd, text).text

        def done(p, result, region):
            if region is None:
                self._replace_page_text(p, result)
            else:
                self._replace_region(p, region, result)
            self._save_page(p)
            self.show_status(f"管道命令已完成：{cmd[:40]}", 4)

        self._run_tool_async_region(page, "管道命令", work, done)

    # ================================================================== 快速跳转 / 跳转行号

    def open_goto_line(self) -> None:
        """Ctrl+J：输入 1 基行号并定位（复用 page.goto_line）。"""
        page = self._current_page()
        if page is None:
            return
        entry = Gtk.Entry(placeholder_text="行号（从 1 开始）", activates_default=True)
        dialog = Adw.AlertDialog(
            heading="跳转到行",
            body=f"当前文档共 {page.buffer.get_line_count()} 行",
        )
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "取消")
        dialog.add_response("ok", "跳转")
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("ok")
        dialog.connect("response", self._on_goto_line_response, page, entry)
        self._goto_line_dialog = dialog
        dialog.present(self)

    def _on_goto_line_response(self, dialog, response, page, entry) -> None:
        self._goto_line_dialog = None
        if response != "ok":
            return
        raw = entry.get_text().strip()
        try:
            line = int(raw)
        except ValueError:
            self.show_status("请输入有效行号", 3)
            return
        if line < 1:
            self.show_status("行号从 1 开始", 3)
            return
        if self._pages.get(page.doc_id) is not page:
            return
        page.goto_line(line)
        page.view.grab_focus()

    def open_goto_anything(self) -> None:
        """Ctrl+P：笔记库 + 可选项目目录的模糊快速跳转。"""
        from .goto_dialog import GotoDialog

        project_dir = self.store.get_meta("goto_project_dir", "") or ""
        dialog = GotoDialog(
            docs=self.store.all_documents(),
            project_dir=project_dir,
            on_doc=self.open_document,
            on_file=self._goto_open_file,
            on_project_dir_chosen=self._on_goto_project_dir_chosen,
        )
        self._goto_dialog = dialog
        dialog.present(self)

    def _goto_open_file(self, path: str) -> None:
        self.open_file_paths([path])

    def _on_goto_project_dir_chosen(self, path: str) -> None:
        self.store.set_meta("goto_project_dir", path, wait=False)
        self.show_status(f"项目目录已设为：{path}", 4)

    # ================================================================== 远程文件直编（WebDAV / SFTP）

    @staticmethod
    def _run_bg(work, done) -> None:
        """后台线程执行 work() → 主线程回调 done(value, exc)，不阻塞 UI。"""
        import threading

        box = []

        def run():
            try:
                box.append((work(), None))
            except Exception as exc:  # noqa: BLE001
                box.append((None, exc))
            GLib.idle_add(lambda: (done(*box[0]), False)[1])

        threading.Thread(target=run, daemon=True).start()

    def _gateway_for(self, scheme: str, link_id: str = ""):
        """按绑定协议与已保存连接构造网关；配置缺失回退单槽位或返回 None。"""
        from . import dav_direct
        from .sftp_direct import SftpGateway

        if link_id:
            link = self.remote_links.get(link_id)
            if link is not None:
                return link.gateway()
        if scheme == "sftp":
            p = self.sftp_registry.profile
            return SftpGateway(p) if p is not None else None
        cfg = self.cloud.config
        return dav_direct.WebDavGateway(cfg) if cfg is not None else None

    def open_remote_file(self) -> None:
        """统一「打开远程文件」入口：粘贴完整链接或复用 / 管理已保存连接。"""
        from .dav_open_dialog import RemoteConnectDialog

        dialog = RemoteConnectDialog(
            on_url=self._on_remote_url,
            on_saved=self._open_link_target,
            on_remove=self._on_remove_link,
            on_clear=self._on_clear_links,
            links=self.remote_links.all(),
        )
        self._remote_connect_dialog = dialog
        dialog.present(self)

    def _on_remove_link(self, link_id: str):
        self.remote_links.remove(link_id)
        return self.remote_links.all()

    def _on_clear_links(self):
        self.remote_links.clear()
        return self.remote_links.all()

    def _on_remote_url(self, raw: str) -> bool:
        """解析粘贴的完整链接（http(s):// / dav(s):// / sftp://），登记并按目标打开。"""
        from . import dav_direct
        from .sftp_direct import parse_sftp_url

        text = (raw or "").strip()
        if text.lower().startswith("sftp://"):
            profile = parse_sftp_url(text)
            if profile is None or not profile.host:
                self.show_status("SFTP 链接格式不正确，应为 sftp://user:pass@host:port/path", 5)
                return False
            link = self.remote_links.add(
                "sftp", text, host=profile.host, port=profile.port,
                root=profile.root, username=profile.username,
                password=profile.password,
            )
        else:
            cfg = dav_direct.parse_dav_url(text)
            if cfg is None:
                self.show_status(
                    "链接格式不正确，请粘贴完整 http(s)://、dav(s):// 或 sftp:// 链接", 5
                )
                return False
            link = self.remote_links.add(
                "webdav", text, server_url=cfg.server_url, root=cfg.root,
                username=cfg.username, password=cfg.password,
            )
        self._open_link_target(link)
        return True

    def _open_link_target(self, link) -> None:
        """直接打开已保存连接指向的目标：文件立即下载，目录直达该层浏览。"""
        gateway = link.gateway()
        scheme = link.scheme
        root = link.root.strip("/")

        def work():
            return gateway.stat("")

        def done(entry, exc):
            if exc is not None:
                self.show_status(f"连接远程地址失败：{exc}", 0)
                return
            if entry is not None and not entry.is_dir:
                self._on_dav_file_chosen(
                    "", entry, gateway, scheme,
                    display_name=Path(root).name, link_id=link.id,
                )
            else:
                self._open_remote_browser(gateway, scheme, link_id=link.id)

        self._run_bg(work, done)

    def open_dav_file(self) -> None:
        """兼容旧动作 win.dav-open：直接打开已配置的 WebDAV 浏览框。"""
        self._open_webdav_browser()

    def _open_remote_browser(self, gateway, scheme: str, initial_dir: str = "",
                             link_id: str = "") -> None:
        """按统一网关打开远程浏览弹框（WebDAV / SFTP 共用）。"""
        from .dav_open_dialog import DavOpenDialog

        if scheme == "sftp":
            p = gateway.profile
            title = "打开远程文件（SFTP）"
            subtitle = f"sftp://{p.username}@{p.host}:{p.port}/{p.root}"
        else:
            cfg = gateway.cfg
            title = "打开远程文件（WebDAV）"
            subtitle = cfg.server_url
        dialog = DavOpenDialog(
            gateway,
            on_open=lambda path, entry: self._on_dav_file_chosen(
                path, entry, gateway, scheme, link_id=link_id
            ),
            title=title,
            subtitle=subtitle,
            initial_dir=initial_dir,
        )
        self._dav_open_dialog = dialog
        dialog.present(self)

    def _open_webdav_browser(self, initial_dir: str = "") -> None:
        """打开 WebDAV 浏览弹框；未配置时回退统一连接弹框。"""
        cfg = self.cloud.config
        if cfg is None:
            self.open_remote_file()
            return
        from . import dav_direct

        self._open_remote_browser(
            dav_direct.WebDavGateway(cfg), "webdav", initial_dir=initial_dir
        )

    def open_sftp_file(self) -> None:
        """打开远程文件（SFTP）：无配置时先粘贴 sftp:// 完整链接。"""
        from .sftp_direct import SftpGateway, parse_sftp_url

        if self.sftp_registry.profile is None:
            entry = Gtk.Entry(
                placeholder_text="sftp://user:pass@host:22/path",
                activates_default=True,
            )
            dialog = Adw.AlertDialog(
                heading="配置 SFTP 连接",
                body="粘贴完整 sftp:// 链接（账号、密码、端口与远端根路径），连接信息加密保存。",
            )
            dialog.set_extra_child(entry)
            dialog.add_response("cancel", "取消")
            dialog.add_response("ok", "连接")
            dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
            dialog.set_default_response("ok")
            dialog.connect("response", self._on_sftp_config_response, entry)
            self._sftp_config_dialog = dialog
            dialog.present(self)
            return
        self._open_sftp_browser()

    def _on_sftp_config_response(self, _dialog, response, entry) -> None:
        from .sftp_direct import parse_sftp_url

        self._sftp_config_dialog = None
        if response != "ok":
            return
        profile = parse_sftp_url(entry.get_text())
        if profile is None:
            self.show_status("SFTP 链接格式不正确，应为 sftp://user:pass@host:port/path", 5)
            return
        self.sftp_registry.save(profile)
        self._open_sftp_browser()

    def _open_sftp_browser(self) -> None:
        from .sftp_direct import SftpGateway

        profile = self.sftp_registry.profile
        self._open_remote_browser(SftpGateway(profile), "sftp")

    def _on_dav_file_chosen(self, remote_path: str, entry, gateway, scheme: str,
                            display_name: str = "", link_id: str = "") -> None:
        from . import dav_direct, formats, fssearch

        identity = gateway.cfg if scheme == "webdav" else gateway.profile
        cache = dav_direct.cache_path_for(
            identity, display_name or remote_path, scheme=scheme
        )

        def work():
            binding = dav_direct.download_remote(
                gateway, remote_path, cache, scheme=scheme
            )
            text, _enc, _bom = fssearch.read_text(cache)
            return binding, text

        def done(pair, exc):
            if exc is not None:
                self.show_status(f"下载远程文件失败：{exc}", 0)
                return
            binding, text = pair
            fmt = formats.fmt_for_path(cache)
            title = cache.stem or cache.name
            doc = self.store.create_document(fmt, title=title)
            saved = replace(doc, content=text, revision=doc.revision + 1)
            self.store.submit_save(saved, wait=True)
            self.store.set_source_path(doc.id, str(cache.resolve()))
            self._disk_baselines[doc.id] = text
            page = self.add_tab(saved, activate=True)
            page.set_language_for_path(str(cache))
            page.set_base_uri(str(cache))
            self._update_source_tooltip(page)
            binding.doc_id = doc.id
            binding.link_id = link_id
            self.remote_registry.register(binding)
            self.show_status(f"已打开远程文件：{remote_path}（Ctrl+S 写回远端）", 5)

        self._run_bg(work, done)

    def _save_remote_file(self, page, binding, linked: str) -> None:
        """Ctrl+S：先写本地缓存 + 内部库 + 版本快照，再带版本比对上传远端。"""
        from . import dav_direct
        from .sftp_direct import SftpConflictException

        scheme = binding.scheme
        gateway = self._gateway_for(scheme, binding.link_id)
        if gateway is None:
            self._write_doc_to_file(page, Path(linked))
            self.show_status("远程配置缺失，仅保存到本地缓存", 0)
            return
        self._write_doc_to_file(page, Path(linked))
        try:
            data = Path(linked).read_bytes()
        except OSError as exc:
            self.show_status(f"读取本地缓存失败：{exc}", 0)
            return

        def work():
            return dav_direct.upload_remote(
                gateway, binding.remote_path, data, binding.etag
            )

        def done(new_etag, exc):
            if exc is None:
                self.remote_registry.update_etag(page.doc_id, new_etag)
                self.show_status(f"已保存到 {scheme.upper()}：{binding.remote_path}", 5)
            elif isinstance(exc, (dav_direct.WebDavConflictException, SftpConflictException)):
                self._handle_dav_conflict(page, binding, gateway)
            else:
                self.show_status(f"远程保存失败（本地缓存已保存）：{exc}", 0)

        self._run_bg(work, done)

    def _handle_dav_conflict(self, page, binding, gateway) -> None:
        """远端版本变化（WebDAV 412 / SFTP mtime）：拉取远端文本给三选一。"""
        from . import dav_direct

        def work():
            data = gateway.get(binding.remote_path)
            entry = gateway.stat(binding.remote_path)
            return dav_direct.decode_bytes(data), (entry.etag if entry else None)

        def done(pair, exc):
            if exc is not None:
                self.show_status(f"远端冲突且无法读取远端内容：{exc}", 0)
                return
            remote_text, remote_etag = pair
            dialog = Adw.AlertDialog(
                heading="远端文件已变更",
                body=(
                    "本地缓存已保存。远端文件在本次编辑期间被更新，请选择处理方式：\n"
                    "「对比」查看双栏差异；「覆盖远端」强制写回当前内容；"
                    "「重载远端」放弃本地改动。"
                ),
            )
            dialog.add_response("cancel", "稍后处理")
            dialog.add_response("diff", "对比")
            dialog.add_response("overwrite", "覆盖远端")
            dialog.add_response("reload", "重载远端")
            dialog.set_response_appearance("overwrite", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.connect(
                "response",
                self._on_dav_conflict_response,
                page, binding, gateway, remote_text, remote_etag,
            )
            self._dav_conflict_dialog = dialog
            dialog.present(self)

        self._run_bg(work, done)

    def _on_dav_conflict_response(
        self, _dialog, response, page, binding, gateway, remote_text, remote_etag
    ) -> None:
        self._dav_conflict_dialog = None
        from . import dav_direct

        if response == "diff":
            from .versions_dialog import VersionDiffWindow

            win = VersionDiffWindow(
                self,
                left_text=page.snapshot_text(),
                right_text=remote_text,
                left_label="当前编辑",
                right_label="远端",
            )
            win.present()
            return
        if response == "cancel":
            return
        if response == "reload":
            self._replace_page_text(page, remote_text)
            self._save_page(page, wait=True)
            try:
                from .store import _atomic_write

                _atomic_write(Path(binding.cache_path), remote_text.encode("utf-8"), mode=0o644)
            except OSError as exc:
                self.show_status(f"刷新本地缓存失败：{exc}", 0)
            self._disk_baselines[page.doc_id] = remote_text
            self.remote_registry.update_etag(page.doc_id, remote_etag)
            self.show_status("已重载远端内容", 4)
            return
        if response == "overwrite":
            def work():
                return dav_direct.upload_remote(
                    gateway, binding.remote_path,
                    Path(binding.cache_path).read_bytes(), None,
                )

            def done(new_etag, exc):
                if exc is None:
                    self.remote_registry.update_etag(page.doc_id, new_etag)
                    self.show_status(f"已强制覆盖远端：{binding.remote_path}", 5)
                else:
                    self.show_status(f"覆盖远端失败：{exc}", 0)

            self._run_bg(work, done)

    # ================================================================== 本机文件：打开 / 保存 / 拖放

    def _build_open_filters(self) -> Gio.ListStore:
        filters = Gio.ListStore.new(Gtk.FileFilter)
        md_filter = Gtk.FileFilter(name="Markdown")
        for ext in sorted(formats.FORMAT_EXTS["md"]):
            md_filter.add_pattern(f"*{ext}")
        md_filter.add_mime_type("text/markdown")
        txt_filter = Gtk.FileFilter(name="文本文件")
        txt_filter.add_pattern("*.txt")
        txt_filter.add_mime_type("text/plain")
        code_filter = Gtk.FileFilter(name="代码 / 标记 / 数据")
        for ext in sorted(formats.TEXT_EXTS):
            code_filter.add_pattern(f"*{ext}")
        all_filter = Gtk.FileFilter(name="所有文件")
        all_filter.add_pattern("*")
        filters.append(md_filter)
        filters.append(txt_filter)
        filters.append(code_filter)
        filters.append(all_filter)
        return filters

    def open_file(self) -> None:
        """Ctrl+O：文件选择器打开一个或多个本机文件，各占一个新标签。"""
        dialog = Gtk.FileDialog(title="打开文件", modal=True)
        dialog.set_filters(self._build_open_filters())
        dialog.open_multiple(self, None, self._on_files_chosen, None)

    def _on_files_chosen(self, dialog, result, _data) -> None:
        try:
            files = dialog.open_multiple_finish(result)
        except GLib.Error:
            return
        if files is None:
            return
        paths = [f.get_path() for f in files if f.get_path()]
        if paths:
            self.handle_dropped_files(paths)

    def open_file_paths(self, paths_list: list[str]) -> None:
        """把本机文本文件作为新标签打开（同一路径已打开则切换到既有标签）。"""
        opened = 0
        last_opened: Path | None = None
        for raw in paths_list:
            path = Path(raw).expanduser()
            try:
                resolved = path.resolve()
            except OSError:
                resolved = path
            # 已作为标签打开过 → 直接切换
            existing = self._find_page_by_source(str(resolved))
            if existing is not None:
                self.tabview.set_selected_page(existing.tab)
                last_opened = resolved
                continue
            try:
                text, spec = _read_text_file(resolved)
            except (OSError, ValueError) as exc:
                self.show_status(f"无法打开 {resolved.name}：{exc}", 5)
                continue
            fmt = formats.fmt_for_path(resolved)
            title = resolved.stem or resolved.name
            try:
                doc = self.store.create_document(fmt, title=title)
            except RuntimeError as exc:
                self.show_status(f"创建文档失败：{exc}", 5)
                continue
            self._set_doc_encoding(doc.id, spec)
            saved = replace(doc, content=text, revision=doc.revision + 1)
            self.store.submit_save(saved, wait=True)
            self.store.set_source_path(doc.id, str(resolved))
            self._disk_baselines[doc.id] = text
            page = self.add_tab(saved, activate=True)
            page.revision = saved.revision
            page.set_language_for_path(str(resolved))
            page.set_base_uri(str(resolved))
            self._update_source_tooltip(page)
            last_opened = resolved
            opened += 1
        if opened:
            self._rebuild_recent_menu()
        if last_opened is not None and getattr(self, "sidebar", None) is not None:
            # 手动打开/拖放打开：磁盘树自动定位到该文件所在目录
            self.sidebar.reveal_local_path(last_opened)

    def _find_page_by_source(self, source: str) -> EditorPage | None:
        for page in self._pages.values():
            linked = self.store.source_path_of(page.doc_id)
            if linked == source:
                return page
        return None

    # ================================================================== 目录搜索 / 批量替换

    def open_folder_search(self) -> None:
        """Ctrl+Shift+F：在用户指定的真实目录中搜索。"""
        from .fssearch_ui import FolderSearchDialog

        # 必须持有引用：Adw.Dialog 在 Python 侧没有强引用时可能被 GC 掉
        self._folder_dialog = FolderSearchDialog(self)
        self._folder_dialog.present(self)

    def open_folder_replace(self) -> None:
        """Ctrl+Shift+H：在用户指定的真实目录中批量替换。"""
        from .fssearch_ui import FolderReplaceDialog

        self._folder_dialog = FolderReplaceDialog(self)
        self._folder_dialog.present(self)

    def open_folder_replace_for(
        self,
        *,
        folder: Path | str | None = None,
        find_text: str = "",
        options: dict | None = None,
        only_file: Path | str | None = None,
    ):
        """从「在目录中搜索」的结果行进入替换：带目录、查找内容与选项。

        `only_file` 给出时，预览完成后只勾选该文件（其余文件列出来但不勾选），
        避免「我只是想改这一个文件」变成整目录批量改写。
        """
        from .fssearch_ui import FolderReplaceDialog

        dialog = FolderReplaceDialog(
            self, find_text=find_text, folder=folder, options=options, only_file=only_file
        )
        self._folder_dialog = dialog
        dialog.present(self)
        return dialog

    def open_path_at_line(
        self, path: Path | str, line: int, column: int = 0, length: int = 0
    ) -> None:
        """打开文件（已打开则切换）并把光标定位到指定行，可选中命中文本。"""
        target = Path(path)
        self.open_file_paths([str(target)])
        try:
            resolved = str(target.resolve())
        except OSError:
            resolved = str(target)
        page = self._find_page_by_source(resolved)
        if page is None:
            return
        self.tabview.set_selected_page(page.tab)
        page.goto_line(line, column, length)

    def reload_source_tabs(
        self, paths_changed: list[Path], previous: dict[str, str] | None = None
    ) -> tuple[int, int]:
        """磁盘文件被外部改写后，刷新已打开且内容未变的标签。

        `previous` 是「替换前该文件的完整内容」。只有当前编辑内容与它完全一致时才刷新，
        否则说明用户在应用内改过（自动保存只写库、不写源文件），刷新会丢掉这些修改。
        返回 (已刷新数, 因内容已变化而跳过的数量)。
        """
        changed = {str(Path(p)) for p in paths_changed}
        previous = previous or {}
        reloaded = 0
        skipped = 0
        for page in list(self._pages.values()):
            src = self.store.source_path_of(page.doc_id)
            if not src or src not in changed:
                continue
            before = previous.get(src)
            if before is None or page.snapshot_text() != before:
                skipped += 1
                continue
            try:
                text, spec = _read_text_file(Path(src))
            except (OSError, ValueError):
                continue
            self._set_doc_encoding(page.doc_id, spec)
            self._apply_reloaded_text(page, text, announce=False)
            reloaded += 1
        if skipped:
            self.show_status(f"{skipped} 个标签在应用内有未保存的修改，未自动刷新，请手动核对", 8)
        return reloaded, skipped

    # ---- 文档保存编码与换行符（1.18.48） ----

    @staticmethod
    def _encoding_key(doc_id: str) -> str:
        return f"encoding:{doc_id}"

    def _doc_encoding(self, doc_id: str) -> "doc_encoding.DocEncoding":
        from . import doc_encoding

        return doc_encoding.parse_spec(self.store.get_meta(self._encoding_key(doc_id)))

    def _set_doc_encoding(self, doc_id: str, spec: "doc_encoding.DocEncoding") -> None:
        from . import doc_encoding

        self.store.set_meta(self._encoding_key(doc_id), doc_encoding.format_spec(spec))

    def set_doc_encoding_choice(self, choice: str) -> None:
        """切换当前文档的保存编码（含 BOM），并立即写回已关联的本机文件。"""
        from . import doc_encoding

        page = self._current_page()
        if page is None or not page.doc_id:
            return
        spec = doc_encoding.from_choice(choice, self._doc_encoding(page.doc_id))
        if spec == self._doc_encoding(page.doc_id):
            self.show_status(f"保存编码已是 {spec.label()}", 3)
            return
        self._set_doc_encoding(page.doc_id, spec)
        linked = self.store.source_path_of(page.doc_id)
        if linked and self.remote_registry.get(page.doc_id) is None:
            self._write_doc_to_file(page, Path(linked))
        self.show_status(f"保存编码：{spec.label()}" + ("（已写回文件）" if linked else "（写盘生效）"), 4)

    def set_doc_line_ending_choice(self, line_ending: str) -> None:
        """切换当前文档的换行符（LF / CRLF），并立即写回已关联的本机文件。"""
        from . import doc_encoding

        page = self._current_page()
        if page is None or not page.doc_id:
            return
        spec = doc_encoding.with_line_ending(self._doc_encoding(page.doc_id), line_ending)
        if spec == self._doc_encoding(page.doc_id):
            self.show_status(f"换行符已是 {spec.label()}", 3)
            return
        self._set_doc_encoding(page.doc_id, spec)
        linked = self.store.source_path_of(page.doc_id)
        if linked and self.remote_registry.get(page.doc_id) is None:
            self._write_doc_to_file(page, Path(linked))
        self.show_status(f"换行符：{line_ending}" + ("（已写回文件）" if linked else "（写盘生效）"), 4)

    def save_active_to_file(self) -> None:
        """Ctrl+S：已关联文件 → 原子写回该文件；未关联 → 弹出另存为。"""
        page = self._current_page()
        if page is None:
            return
        linked = self.store.source_path_of(page.doc_id)
        if linked:
            remote = self.remote_registry.get(page.doc_id)
            if remote is not None:
                self._save_remote_file(page, remote, linked)
            else:
                self._write_doc_to_file(page, Path(linked))
        else:
            self.save_active_as()

    def save_active_as(self) -> None:
        page = self._current_page()
        if page is None:
            return
        ext = {"md": "md", "html": "html"}.get(page.format, "txt")
        dialog = Gtk.FileDialog(
            title="保存到本机文件", modal=True, initial_name=f"{page.title}.{ext}"
        )
        dialog.save(self, None, self._on_save_as_target, (page,))

    def _on_save_as_target(self, dialog, result, data) -> None:
        try:
            file = dialog.save_finish(result)
        except GLib.Error:
            return
        if file is None:
            return
        path = file.get_path()
        if path:
            self._write_doc_to_file(data[0], Path(path), link=True)

    def _write_doc_to_file(self, page: EditorPage, path: Path, *, link: bool = False) -> None:
        """内容先落内部库（自动保存机制不受影响），再原子写到本机文件。"""
        self._save_page(page, wait=True)
        # 手动保存版本快照：每次写盘前拍一份（内容同上次跳过，每文档保留上限见 versions.py）
        from . import versions as _versions

        _ext = {"md": "md", "html": "html"}.get(page.format, page.format)
        try:
            _versions.snapshot(page.doc_id, page.snapshot_text(), ext=_ext)
        except OSError:
            pass  # 快照失败不阻塞保存
        from .store import _atomic_write
        from . import doc_encoding

        try:
            spec = self._doc_encoding(page.doc_id)
            _atomic_write(path, doc_encoding.encode(page.snapshot_text(), spec), mode=0o644)
        except OSError as exc:
            self.show_status(f"保存失败：{exc}", 0)
            self._set_save_ui("error", f"写入 {path.name} 失败")
            return
        # 磁盘已与编辑器一致：刷新基线，此后重载无需确认
        self._disk_baselines[page.doc_id] = page.snapshot_text()
        if link:
            self.store.set_source_path(page.doc_id, str(path.resolve()))
            page.set_language_for_path(str(path))
            page.set_base_uri(str(path))
            # 首次关联文件 / 另存到新路径：标签名同步为文件名，命名规则与「打开文件」一致（stem 优先）
            new_title = path.stem or path.name
            if new_title and new_title != page.title:
                page.title = new_title
                page.tab.set_title(new_title)
                self.store.rename(page.doc_id, new_title)
                self._rebuild_recent_menu()
                self._schedule_sidebar_refresh()
            self._update_source_tooltip(page)
            if getattr(self, "sidebar", None) is not None:
                self.sidebar.reveal_local_path(path)
        basename = path.name
        self._file_save_banner_until = time.time() + 3.0
        self._set_save_ui("saved", f"已保存到 {basename}")
        self.save_label.set_tooltip_text(str(path))
        self.show_status(f"已保存到 {path}", 5)

    def _update_source_tooltip(self, page: EditorPage) -> None:
        linked = self.store.source_path_of(page.doc_id)
        page.tab.set_tooltip(f"{page.title}\n{linked}" if linked else page.title)

    def handle_dropped_files(self, paths_list: list[str]) -> None:
        """拖放入口：图片插入引用；文本/Markdown 打开为新标签；二进制提示。"""
        images: list[str] = []
        docs: list[str] = []
        for raw in paths_list:
            suffix = Path(raw).suffix.lower()
            if suffix in IMAGE_EXTS:
                images.append(raw)
            elif suffix in MD_EXTS or suffix in TEXT_EXTS:
                docs.append(raw)
            else:
                # 无扩展名/未知扩展名：探测是否为文本
                try:
                    head = Path(raw).read_bytes()[:4096]
                except OSError as exc:
                    self.show_status(f"无法读取 {Path(raw).name}：{exc}", 5)
                    continue
                if b"\x00" not in head:
                    docs.append(raw)
                else:
                    self.show_status(f"不支持打开二进制文件 {Path(raw).name}", 5)
        if images:
            self.import_images(images)
        if docs:
            self.open_file_paths(docs)

    # ================================================================== 图片

    def import_images(self, paths_list: list) -> None:
        """选择器 / 拖放入口。

        文档已关联本机文件时，直接写相对路径引用（如 `![](../024907.png)`），
        不复制图片——文件留在原位，便于与同目录的 Markdown 一起移动或版本管理。
        未关联文件（还没保存到磁盘）时没有可用的基准目录，退回到应用资源目录导入。
        """
        page = self._current_page()
        if page is None:
            return
        linked = self.store.source_path_of(page.doc_id)
        imported: list[tuple[str, str]] = []
        for path in paths_list:
            rel = ""
            name = ""
            if linked:
                ref = assets.relative_image_ref(linked, path)
                if ref is not None:
                    rel, name = ref
            if not rel:
                try:
                    rel, name = assets.import_image(page.doc_id, path)
                except (OSError, ValueError) as exc:
                    self.show_status(f"导入图片失败：{exc}")
                    continue
            imported.append((rel, name))
        if not imported:
            return
        page.buffer.begin_user_action()
        for rel, _name in imported:
            if page.format == "md":
                text = f"![]({rel})\n"
            else:
                text = f"{rel}\n"
            page.buffer.insert_at_cursor(text)
        page.buffer.end_user_action()
        self._save_page(page)

    def choose_image(self) -> None:
        dialog = Gtk.FileDialog(title="插入图片")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        image_filter = Gtk.FileFilter(name="图片文件")
        image_filter.add_mime_type("image/*")
        filters.append(image_filter)
        dialog.set_filters(filters)
        dialog.open(self, None, self._on_image_chosen, None)

    def _on_image_chosen(self, dialog, result, _data) -> None:
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return
        if file is None:
            return
        path = file.get_path()
        if path:
            self.import_images([path])

    # ================================================================== PDF

    def export_pdf(self) -> None:
        page = self._current_page()
        if page is None:
            return
        if page.format != "md":
            self.show_status("仅 Markdown 文档支持 PDF 导出")
            return
        from . import pdfexport

        suggested = page.title or "未命名"
        dialog = Gtk.FileDialog(title="导出 PDF", initial_name=f"{suggested}.pdf")
        dialog.save(self, None, self._on_pdf_target, (page,))

    def _on_pdf_target(self, dialog, result, data) -> None:
        try:
            file = dialog.save_finish(result)
        except GLib.Error:
            return
        if file is None:
            return
        page = data[0]
        out_path = file.get_path()
        self._set_save_ui("saving", f"正在导出 PDF…")
        from . import pdfexport

        pdfexport.export_pdf(
            page.snapshot_text(),
            out_path,
            on_done=lambda p: GLib.idle_add(self._pdf_done, p),
            on_error=lambda msg: GLib.idle_add(self._pdf_error, msg),
            parent=self,
            on_fallback=lambda reason: GLib.idle_add(
                self._pdf_fallback_notice, reason),
        )

    def _pdf_fallback_notice(self, reason: str) -> bool:
        self.show_status(reason, 6)
        return False

    def _pdf_done(self, path: str) -> bool:
        self._set_save_ui("saved", "已保存")
        self.show_status(f"已导出：{path}", 5)
        return False

    def _pdf_error(self, message: str) -> bool:
        self._set_save_ui("saved", "已保存")
        self.show_status(f"PDF 导出失败：{message}", 0)
        return False

    # ================================================================== 已关闭/删除

    def _on_reopen_doc(self, _action, value) -> None:
        self.open_document(value.get_string())

    def on_captured(self, doc_id: str, doc_title: str, created: bool) -> None:
        """外部捕获（app.capture）落库后的窗口侧反馈。

        窗口开着时：toast + 刷新侧栏；目标文档恰在本窗口打开且无未保存修改，
        则就地重载把追加内容显示出来（不切换标签）；有未保存修改则只提示核对，
        避免覆盖用户输入。
        """
        page = self._pages.get(doc_id)
        if page is not None:
            doc = self.store.get(doc_id)
            if doc is None:
                pass
            elif page.dirty:
                self.show_status(f"「{doc_title}」正在编辑：外部追加已入库，请核对", 6)
            else:
                page.load_document(doc.id, doc.title, doc.format, doc.content, doc.revision)
                if page.tab is not None:
                    page.tab.set_title(doc.title or "未命名")
                    page.tab.set_tooltip(doc.title or "未命名")
        verb = "新建" if created else "已追加到"
        self.show_status(f"{verb}笔记「{doc_title}」", 4)
        self._schedule_sidebar_refresh()

    def open_document(self, doc_id: str) -> EditorPage | None:
        """打开文档：已在本窗口打开则切换标签；已关闭则从库里重新开一个标签。"""
        for page in self._pages.values():
            if page.doc_id == doc_id:
                if page.tab is not None:
                    self.tabview.set_selected_page(page.tab)
                return page
        doc = self.store.get(doc_id)
        if doc is None:
            self.show_status("该笔记已不存在（可能被删除）", 4)
            return None
        self.store.set_state(doc_id, "open")
        index = min(self.tabview.get_n_pages(), doc.sort_index)
        page = EditorPage(window=self)
        page.set_outline_visible(self.outline_toggle.get_active(), animate=False)
        page.load_document(doc.id, doc.title, doc.format, doc.content, doc.revision)
        self._configure_page_for_source(page)
        page.set_mode(self._doc_mode_of(doc.id), initial=True)
        page.set_scheme(Adw.StyleManager.get_default().get_dark())
        page.set_writing_width(self._writing_pct())
        self._apply_typewriter_state(page)
        self._apply_wrap_state(page)
        self._apply_scroll_sync_state(page)
        self._apply_code_block_wrap_state(page)
        self._restore_cursor(page)
        page.connect("edited", self._on_page_edited, page)
        page.connect("stats-changed", self._on_page_stats, page)
        page.connect("cursor-moved", self._on_page_cursor, page)
        page.connect("selection-changed", self._on_page_selection, page)
        page.preview.connect("fold-changed", self._on_preview_fold_changed, page)
        page.connect("request-toast", self._on_page_request_toast, page)
        page.buffer.connect("notify::can-undo", self._on_undo_state_changed, page)
        page.buffer.connect("notify::can-redo", self._on_undo_state_changed, page)
        self._pages[doc.id] = page
        tab = self.tabview.insert(page, index)
        tab.set_title(doc.title or "未命名")
        tab.set_tooltip(doc.title or "未命名")
        tab.set_icon(Gio.ThemedIcon.new(FORMAT_ICON.get(doc.format, "text-x-generic-symbolic")))
        page.tab = tab
        self.tabview.set_selected_page(tab)
        self._persist_order()
        self._schedule_sidebar_refresh()
        return page

    def rename_document_by_id(self, doc_id: str) -> None:
        doc = self.store.get(doc_id)
        if doc is None:
            return
        entry = Gtk.Entry(text=doc.title, activates_default=True)
        dialog = Adw.AlertDialog(heading="重命名", body="为笔记设置一个名称")
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "取消")
        dialog.add_response("ok", "确定")
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("ok")
        dialog.connect("response", self._on_rename_by_id, doc_id, entry)
        dialog.present(self)

    def _on_rename_by_id(self, _dialog, response, doc_id, entry) -> None:
        if response != "ok":
            return
        title = entry.get_text().strip() or "未命名"
        self.store.rename(doc_id, title)
        page = self._pages.get(doc_id)
        if page is not None:
            page.title = title
            if page.tab is not None:
                page.tab.set_title(title)
            self._save_page(page, wait=False)
        self._schedule_sidebar_refresh()

    def delete_document_by_id(self, doc_id: str) -> None:
        doc = self.store.get(doc_id)
        if doc is None:
            return
        dialog = Adw.AlertDialog(
            heading="永久删除？",
            body=f"将永久删除「{doc.title}」及其内容与图片资源。此操作不可撤销。",
        )
        dialog.add_response("cancel", "取消")
        dialog.add_response("delete", "永久删除")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", self._on_delete_by_id, doc_id)
        dialog.present(self)

    def _on_delete_by_id(self, _dialog, response, doc_id) -> None:
        if response != "delete":
            return
        self._delete_document_now(doc_id)

    def _delete_document_now(self, doc_id: str) -> None:
        page = self._pages.pop(doc_id, None)
        self._disk_baselines.pop(doc_id, None)
        self._cancel_timer(doc_id)
        assets.remove_assets(doc_id)
        from . import versions as _versions

        _versions.remove_doc(doc_id)
        self._save_annotations(ann_mod.drop_doc(self.store.get_meta(ann_mod.META_KEY), doc_id))
        self.remote_registry.unregister(doc_id)
        self.store.delete_document(doc_id)
        if page is not None and page.tab is not None:
            self.tabview.close_page(page.tab)
        self._rebuild_recent_menu()
        self._schedule_sidebar_refresh()

    def delete_current_document(self) -> None:
        page = self._current_page()
        if page is None:
            return
        dialog = Adw.AlertDialog(
            heading="永久删除？",
            body=f"将永久删除「{page.title}」及其内容与图片资源。此操作不可撤销。",
        )
        dialog.add_response("cancel", "取消")
        dialog.add_response("delete", "永久删除")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", self._on_delete_confirmed, page)
        dialog.present(self)

    def _on_delete_confirmed(self, dialog, response, page) -> None:
        if response != "delete":
            return
        self._delete_document_now(page.doc_id)

    # ================================================================== WebDAV 云同步设置

    def sync_now_or_settings(self) -> None:
        """右上角「同步」/「立即同步」：未配置服务器时先弹云同步设置。"""
        if not self.cloud.config_url():
            self.show_cloud_settings()
        else:
            self.cloud.sync_async()

    def show_cloud_settings(self) -> None:
        """zibsolk 同方案 WebDAV 同步设置（本地一层目录 ↔ WebDAV root，手动触发）。"""
        dlg = SyncDialog(
            self.cloud.config,
            self.cloud.local_dir,
            self.cloud.policy,
            lambda cfg, local_dir, policy: self.cloud.save_config(cfg, local_dir, policy),
            lambda: self.cloud.sync_now(),
            parent=self,
        )
        self._cloud_dialog = dlg  # 防 GC
        dlg.present(self)  # Adw.Dialog 需显式 present(parent) 才显示（同「在目录中搜索」）
        self._cloud_dialog_built = True  # 测试断言：对话框构建完整走完

    # ================================================================== 清理与维护

    def toggle_sidebar_autohide(self) -> None:
        enabled = self.store.get_meta("sidebar_autohide", "1") == "1"
        self.store.set_meta("sidebar_autohide", "0" if enabled else "1", wait=True)
        self.show_status(f"选中笔记后自动隐藏侧栏：{'已关闭' if enabled else '已开启'}", 3)

    def purge_closed_documents(self) -> None:
        """批量永久删除 state='closed' 的笔记（先确认，再走写线程单事务）。"""
        docs = self.store.closed_documents()
        if not docs:
            self.show_status("没有已关闭的笔记", 3)
            return
        targets = [d for d in docs if d.id not in self._pages]
        if not targets:
            self.show_status("已关闭的笔记都在标签中打开，未删除", 4)
            return
        total = sum(len(d.content.encode("utf-8")) for d in targets)
        body = (
            f"将永久删除 {len(targets)} 篇已关闭笔记（正文约 {_human_size(total)}）"
            "及其图片资源。\n\n"
            "已关闭笔记可从侧栏「最近更新」重新打开，清除后无法恢复；"
            "关联的本机原文件不受影响。"
        )
        dialog = Adw.AlertDialog(heading="清除已关闭的笔记？", body=body)
        dialog.add_response("cancel", "取消")
        dialog.add_response("purge", "永久清除")
        dialog.set_response_appearance("purge", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.connect("response", self._on_purge_closed)
        dialog.present(self)

    def _on_purge_closed(self, _dialog, response) -> None:
        if response != "purge":
            return
        report = self.store.purge_closed_documents(keep_ids=set(self._pages))
        from . import versions as _versions

        _known = {d.id for d in self.store.all_documents()}
        _versions.sweep_missing(_known)
        self._rebuild_recent_menu()
        self._schedule_sidebar_refresh(0)
        title = f"已清除 {report.purged_docs} 篇已关闭笔记"
        if report.errors:
            title += f"（{len(report.errors)} 项文件未删除）"
        self.show_status(title, 5)

    def run_maintenance(self) -> None:
        """清理孤儿文件 + VACUUM。先扫描出计数与体积，确认后才动数据目录。"""
        scan = self.store.scan_orphans()
        items: list[str] = []
        if scan.orphan_notes:
            items.append(
                f"镜像文件 {scan.orphan_notes} 个（{_human_size(scan.orphan_notes_bytes)}）"
            )
        if scan.orphan_assets:
            items.append(
                f"图片资源 {scan.orphan_assets} 个（{_human_size(scan.orphan_assets_bytes)}）"
            )
        if scan.orphan_journals:
            items.append(f"恢复日志 {scan.orphan_journals} 个")
        if scan.stale_meta:
            items.append(f"失效映射 {scan.stale_meta} 条")
        reclaimable = scan.db_free_bytes >= 256 * 1024
        if not items and not reclaimable:
            self.show_status("数据目录已无需要清理的内容", 3)
            return

        lines: list[str] = []
        if items:
            lines.append("将删除本应用数据目录内无对应笔记的文件：")
            lines.extend(f"· {text}" for text in items)
        if reclaimable:
            lines.append(f"\n数据库可回收约 {_human_size(scan.db_free_bytes)} 空闲页。")
        lines.append(
            "\n只处理 notes/、assets/、recovery/ 三个目录，不触碰你关联的本机原文件。"
        )
        dialog = Adw.AlertDialog(heading="清理孤儿文件并压缩数据库？", body="\n".join(lines))
        dialog.add_response("cancel", "取消")
        dialog.add_response("run", "开始清理")
        dialog.set_response_appearance("run", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("run")
        dialog.connect("response", self._on_maintenance_confirmed)
        dialog.present(self)

    def _on_maintenance_confirmed(self, _dialog, response) -> None:
        if response != "run":
            return
        report = self.store.maintain(vacuum=True)
        self._rebuild_recent_menu()
        self._schedule_sidebar_refresh(0)
        if report.total_orphans:
            title = (
                f"已清理 {report.total_orphans} 个孤儿文件"
                f"（{_human_size(report.orphan_bytes)}）"
            )
        elif report.vacuumed:
            title = "数据库已压缩"
        else:
            title = "没有需要清理的内容"
        if report.vacuumed:
            title += (
                f"；数据库 {_human_size(report.db_bytes_before)} → "
                f"{_human_size(report.db_bytes_after)}"
            )
        if report.errors:
            title += f"；{len(report.errors)} 项未完成"
        self.show_status(title, 6)

    # ================================================================== 快捷键说明

    def show_shortcuts(self) -> None:
        """用代码构建快捷键对话框。

        旧实现用 Gtk.Builder + XML 字符串，libadwaita 1.9 删掉了
        `AdwShortcutsSection.section-name` 与 `max-height` 两个属性，Builder 报
        「Invalid property」后走 g_error 直接终止进程——菜单点「键盘快捷键」就退出。
        代码构建不存在这个失效模式，且加速键可逐个校验。
        """
        dialog = Adw.ShortcutsDialog()
        for section_name, items in SHORTCUTS:
            section = Adw.ShortcutsSection(title=section_name)
            for accelerator, title in items:
                item = Adw.ShortcutsItem(title=title)
                if accelerator:
                    ok, _key, _mods = Gtk.accelerator_parse(accelerator)
                    if ok:
                        item.set_accelerator(accelerator)
                section.add(item)
            dialog.add(section)
        self._shortcuts_dialog = dialog  # 保持引用，避免被 GC 后窗口消失
        dialog.present(self)

    # ================================================================== 生命周期

    def _restore_geometry(self) -> None:
        width = self.store.get_meta("window_w")
        height = self.store.get_meta("window_h")
        if width and height:
            try:
                self.set_default_size(int(width), int(height))
            except ValueError:
                pass
        if self.store.get_meta("maximized") == "1":
            self.maximize()

    def restore_session(self) -> list[str]:
        """启动恢复：返回恢复说明。"""
        docs = self.store.open_documents()
        notes: list[str] = []
        if not docs:
            # 不在这里急着建空白标签：若是「双击文件」启动，do_open 会马上
            # 打开文件，先建空白标签就会多出一个空页面
            self.set_mode(self.store.get_meta("view_mode", MODE_SOURCE))
            return notes
        for doc in docs:
            self.add_tab(doc, activate=False)
        active = self.store.get_meta("active_doc")
        selected = False
        for i in range(self.tabview.get_n_pages()):
            page = self.tabview.get_nth_page(i).get_child()
            if page is not None and page.doc_id == active:
                self.tabview.set_selected_page(self.tabview.get_nth_page(i))
                selected = True
                break
        if not selected:
            self.tabview.set_selected_page(self.tabview.get_nth_page(0))
        # 每文档模式：各页已在 add_tab 时按 mode:<doc_id> 恢复；
        # 窗口模式 / 按钮跟随当前选中文档，不再用全局 view_mode 覆盖全部页。
        tab = self.tabview.get_selected_page()
        page = tab.get_child() if tab is not None else None
        if page is not None:
            self.set_mode(page.mode)
        # 启动恢复时窗口尚未显示，grab_focus 无效 → 重开后打字没反应（需切
        # 一次模式才激活）。窗口首次显示后再补一次焦点。
        self._focus_after_map = True
        self.connect("map", self._on_map_focus_restore)
        return notes

    def _on_map_focus_restore(self, *_args) -> None:
        if not getattr(self, "_focus_after_map", False):
            return
        self._focus_after_map = False
        GLib.idle_add(self._focus_current_view)

    def _focus_current_view(self) -> bool:
        if self._closing:
            return False
        page = self._current_page()
        if page is not None and self.mode != MODE_PREVIEW:
            page.view.grab_focus()
        return False

    def _persist_session(self) -> None:
        width, height = self.get_default_size()
        self.store.set_meta("window_w", str(width))
        self.store.set_meta("window_h", str(height))
        self.store.set_meta("maximized", "1" if self.is_maximized() else "0")
        page = self._current_page()
        if page is not None:
            self.store.set_meta("active_doc", page.doc_id)
        for item in self._pages.values():
            self._save_cursor(item)
            self._save_doc_mode(item)

    def _on_close_request(self, _window) -> bool:
        if self._closing:
            return False
        self._closing = True
        # 退出前同步落盘：不询问、不丢内容
        for page in list(self._pages.values()):
            self._cancel_timer(page.doc_id)
            if page.dirty:
                self._save_page(page, wait=True)
        self._persist_session()
        self.store.flush()
        self.store.close()
        return False  # 允许关闭

    # ------------------------------------------------------------------ WebDAV 云同步

    def _on_cloud_status(self, text: str) -> None:
        """云同步状态回调（工作线程内触发）→ 主线程 toast + 标题栏同步按钮 tooltip。"""
        def show() -> bool:
            self.show_status(text, 5)
            if getattr(self, "sync_button", None) is not None:
                self.sync_button.set_tooltip_text(f"同步：{text}")
            return False
        GLib.idle_add(show)


