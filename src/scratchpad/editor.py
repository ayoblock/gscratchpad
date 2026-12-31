"""编辑器标签页：GtkSource 源码编辑 + 查找替换 + 预览联动。"""

from __future__ import annotations

from pathlib import Path
import re

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")

from gi.repository import Adw, Gdk, GLib, Gio, GObject, Gtk, GtkSource  # noqa: E402

from .preview import PreviewPane  # noqa: E402
from .sidebar import OutlinePanel  # noqa: E402
from .folding import FoldEngine, FoldGutter  # noqa: E402
from .clipboard import set_clipboard_utf8  # noqa: E402
from . import lineops  # noqa: E402
from . import code_comment  # noqa: E402
from . import doc_encoding  # noqa: E402
from . import escapecodec  # noqa: E402
from . import outline as outline_mod  # noqa: E402
from . import scrollsync  # noqa: E402
from . import snippets  # noqa: E402
from . import formats  # noqa: E402

MODE_SOURCE = "source"
MODE_SPLIT = "split"
MODE_PREVIEW = "preview"

# 写作模式：可选百分比与最小行宽（小窗口下防止文本被挤成几个字一行）
WRITING_PCTS = (50, 75, 85)
WRITING_MIN_WIDTH = 360


def writing_target_width(viewport_w: int, pct: int) -> int:
    """写作模式目标宽度：视口宽 × 百分比，下限 360 px 且不超过视口（0 = 关闭）。"""
    if pct <= 0 or viewport_w <= 0:
        return 0
    target = max(WRITING_MIN_WIDTH, round(viewport_w * pct / 100))
    return min(target, viewport_w)


def line_dim_bounds(lines: list[str], idx: int) -> tuple[int, int]:
    """行遮罩：仅光标所在第 idx 行（0 基）保持清晰，其余所有行都遮罩。

    返回清晰行的行区间 [start, end)（0 基左闭右开），恒为 (idx, idx + 1)。
    idx 越界时钳制到首/末行；空文档返回 (0, 0)。
    """
    n = len(lines)
    if n == 0:
        return (0, 0)
    idx = max(0, min(idx, n - 1))
    return (idx, idx + 1)


# 旧名兼容：历史按空行聚段，现语义已改为按行遮罩
paragraph_bounds = line_dim_bounds

# 关联本机文件时的扩展名 → GtkSource 语言 id（用于语法高亮与折叠）
# 由 formats 注册表派生，保证「格式判定」与「高亮语言」单一事实来源
LANG_BY_EXT = {
    ext: formats.lang_for_format(fmt)
    for ext, fmt in formats.EXT_TO_FORMAT.items()
    if formats.lang_for_format(fmt)
}


class EditorPage(Gtk.Box):
    """一个标签页对应的完整编辑视图。"""

    __gsignals__ = {
        "edited": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "stats-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # 光标移动（行 / 列变化）：状态栏 Ln,Col 用
        "cursor-moved": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # 选区变化：状态栏字符/词统计随选区切换（1.18.48）
        "selection-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # 编辑器工具向窗口 toast 通道发提示（如「已在选区内替换 N 处」）
        "request-toast": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, window=None) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)

        self.window = window
        # 页内大纲（方案 B）：折叠态按标签独立，宽度由窗口全局统一记忆
        self._outline_collapsed: set[tuple] = set()
        self.outline_panel = OutlinePanel(window) if window is not None else None
        self.outline_frame: Gtk.Box | None = None
        self.outline_paned: Gtk.Paned | None = None

        self.doc_id: str = ""
        self.title: str = "未命名"
        self.format: str = "txt"
        self.revision: int = 0
        self.mode: str = MODE_SOURCE
        self.dirty: bool = False
        self._lang_id: str = ""          # 由文件扩展名推断的语言（优先于 format）
        self._base_uri: str = ""         # 关联文件所在目录（HTML 预览相对资源用）

        # ---- 源码编辑器
        self.buffer = GtkSource.Buffer()
        self.buffer.connect("changed", self._on_buffer_changed)
        self.view = GtkSource.View.new_with_buffer(self.buffer)
        # 自动换行默认 WORD_CHAR（修订六十，1.18.7）：WORD 模式下无断点的长串
        # （URL / 路径 / 列提取与前后缀操作后的无空格内容）整词放不下也不折，
        # 表现为「列操作后自动换行失效」；WORD_CHAR 词边界优先、仅对放不下的
        # 长串回退到字符折行，普通文本观感与 WORD 一致。开 / 关入口在窗口层
        # win.wrap-mode（关 = WrapMode.NONE）。
        self.view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.view.set_show_line_numbers(True)
        # 当前行高亮：默认开（GtkSourceView 内置，颜色取样式方案 current-line），
        # 偏好在窗口层 win.highlight-current-line（建页经 _apply_typewriter_state 应用）
        self.view.set_highlight_current_line(True)
        self.view.set_left_margin(18)
        self.view.set_right_margin(18)
        self.view.set_top_margin(14)
        self.view.set_bottom_margin(64)
        self.view.set_css_classes(["scratchpad-editor"])
        self.view.add_controller(self._make_drop_controller())
        # 右键菜单：GTK 内置文本菜单（剪切/复制/粘贴/删除/撤销/重做/全选/表情）
        # 之后追加我们的工具项。extra-menu 只增不减，内置项无法也不必移除。
        self.view.set_extra_menu(self._build_context_menu())

        # Tab 触发词展开：CAPTURE 阶段先看一眼，未命中就把 Tab 原样交还给
        # GtkSource 的默认缩进行为（返回 False 即可，不能吞掉）。
        self._trigger_ctrl = Gtk.EventControllerKey()
        self._trigger_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._trigger_ctrl.connect("key-pressed", self._on_trigger_key)
        self.view.add_controller(self._trigger_ctrl)

        self.source_scroller = Gtk.ScrolledWindow()
        self.source_scroller.set_child(self.view)
        self.source_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        # 默认铺满编辑区（写作模式关闭态）。Gtk.ScrolledWindow 的 hexpand 默认是
        # False，不显式打开时宽度会退到最小内容宽，整个编辑器只剩几十像素。
        self.source_scroller.set_hexpand(True)

        # ---- Markdown 格式化入口（1.18.1）：编辑区悬浮条已移除，入口
        # 改到标题栏（主题与同步之间的按钮，弹出灰底单行工具条，
        # 实现在 window.py），格式化逻辑 md_format 保持在本类。

        # ---- 写作模式：把滚动区收窄并在编辑区居中（宽度按百分比可调）
        # 用「Box（撑满）+ 两侧 hexpand 空白 + 固定宽度子滚动区」实现居中，
        # 而不用 Adw.Clamp 系：实测 Adw.ClampScrollable 对 GtkSource.View 不按
        # maximum-size 拉伸（宽度停在 88 字符自然宽度 792px），Adw.Clamp 会切断
        # 垂直滚动（adjustment 恒为 0）；Gtk.Box 内子控件 halign=CENTER 也不生效
        # （实测 x 恒为 0），只有两侧 hexpand 空白能真正均分剩余空间。
        self._writing_pct = 0
        self._writing_state_src: tuple[bool, int] | None = None
        self._writing_state_prev: tuple[bool, int] | None = None
        self._writing_idle: int | None = None
        self._writing_retries = 0

        # ---- 打字机模式：光标行固定于视口百分比处（滚动跟随）
        self._typewriter = False
        self._typewriter_idle: int | None = None
        self._typewriter_yalign = 33     # 光标行目标位置（视口百分比，50=居中）
        self._tw_retries = 0             # 布局校验未完成时的补滚计数

        # ---- 行遮罩：当前行以外的文本叠 TextTag 褪色蒙版（变灰退后）。
        # 用主题前景色降不透明度：亮主题深字变浅、暗主题浅字变暗，都是「向
        # 背景退去」的观感（等效于遮罩，不是真模糊——GTK4 无法对字形做高斯
        # 模糊，评估结论见 TEST_REPORT 修订三十一前评估）。tag 优先级高于
        # 语法高亮，遮罩行整体褪色是预期行为。颜色在 set_scheme 时按当前
        # 主题重算（构造时 style context 可能还没拿到主题色）。
        # 动作名 win.paragraph-dim / meta paragraph_dim / tag 名保留兼容。
        self._dim_on = False
        self._dim_idle: int | None = None
        self._dim_sig: tuple[int, int] | None = None
        self._dim_tag = self.buffer.create_tag("paragraph-dim")
        self._refresh_dim_colors()
        self.buffer.connect("notify::cursor-position", self._on_cursor_moved)
        self.buffer.connect("mark-set", self._on_mark_set)
        self.source_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, hexpand=True, vexpand=True
        )
        self._write_pad_left = Gtk.Box(hexpand=True)
        self._write_pad_right = Gtk.Box(hexpand=True)
        self._write_pad_left.set_visible(False)
        self._write_pad_right.set_visible(False)
        self.source_box.append(self._write_pad_left)
        self.source_box.append(self.source_scroller)
        self.source_box.append(self._write_pad_right)
        self.source_box.connect("notify::width", self._on_source_width_changed)
        self.connect("map", self._on_page_mapped)

        # ---- 查找 / 替换
        self.search_settings = GtkSource.SearchSettings(
            case_sensitive=False, wrap_around=True, regex_enabled=False
        )
        self.search_context = GtkSource.SearchContext.new(self.buffer, self.search_settings)
        self.search_context.set_highlight(True)

        # ---- 折叠（箭头列在行号左侧）
        self._fold_renderer = FoldGutter()
        self._folding = FoldEngine(self.buffer, self.view, self._fold_renderer)
        self._fold_renderer.bind(self._folding)
        self._folding.on_fold_changed = lambda: self.emit("stats-changed")
        # 优先级 -35：小于内置行号渲染器的 -30（LINES），升序从左到右，
        # 保证箭头列在行号左侧。
        left_gutter = self.view.get_gutter(Gtk.TextWindowType.LEFT)
        left_gutter.insert(self._fold_renderer, -35)
        # 行号改为左对齐 + 收窄 xpad：内置行号渲染器按最大行号位数预留宽度且
        # 默认右对齐，长文档下短行号靠右会在箭头与行号之间留下大段空白（截图问题）。
        # 左对齐使行号紧贴箭头列，间距恒定 ~6px，与文档行数无关。
        child = left_gutter.get_first_child()
        while child is not None:
            if isinstance(child, GtkSource.GutterRenderer) and child is not self._fold_renderer:
                child.set_property("xalign", 0.0)
                child.set_property("xpad", 2)
            child = child.get_next_sibling()

        self._build_search_bar()

        # ---- 预览
        self.preview = PreviewPane()

        # ---- 预览区同样接入「设置宽度」：与 source_box 同构的居中布局，
        # 设置宽度时预览 WebView 也收窄居中（方案 A，GTK 布局层）。
        self.preview_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, hexpand=True, vexpand=True
        )
        self._preview_pad_left = Gtk.Box(hexpand=True)
        self._preview_pad_right = Gtk.Box(hexpand=True)
        self._preview_pad_left.set_visible(False)
        self._preview_pad_right.set_visible(False)
        self.preview_box.append(self._preview_pad_left)
        self.preview_box.append(self.preview)
        self.preview_box.append(self._preview_pad_right)
        self.preview_box.connect("notify::width", self._on_source_width_changed)

        # ---- 布局：搜索栏在顶部，下方 [页内大纲 | (源码/预览)] 可拖拽分栏
        self.append(self.search_bar)

        # ---- 分屏滚动同步（1.18.30）：映射与防拉扯判定在 scrollsync.py，
        # 这里只接线。标题锚点缓存由 refresh_preview（split 模式）重建；
        # 折叠活动期间行号映射失真，同步跳过（has_folds）。
        # _scroll_sync_on 由窗口级开关控制（底部栏「同步」按钮），关闭时
        # 双向滚动同步与光标驱动预览跟随一并停用（1.18.33 Q1 拍板）。
        self._scroll_sync_on = True
        self._sync_headings: list = []
        self._src_echo = scrollsync.EchoSuppress()
        self._prev_echo = scrollsync.EchoSuppress()
        self._sync_idle: int | None = None
        self._cursor_sync_idle: int | None = None
        self._vadj = self.source_scroller.get_vadjustment()
        self._vadj.connect("value-changed", self._on_src_scrolled)
        self.preview.scroll_listener = self._on_preview_scrolled
        self.preview.connect("rendered", self._on_preview_rendered)

        self.paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, position=460, hexpand=True, vexpand=True)
        self.paned.set_start_child(self.source_box)
        self.paned.set_end_child(self.preview_box)

        if self.outline_panel is not None:
            self.outline_frame = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                css_classes=["outline-inline"],
            )
            self.outline_frame.set_size_request(160, -1)
            self.outline_frame.append(self.outline_panel)
            width = int(getattr(window, "_outline_width", 240) or 240)
            self._outline_target = width
            self._outline_pending_width = width
            self._outline_retries = 0
            self._outline_ready = False  # 真实宽度分配前不把 position 当用户拖拽
            self._outline_animating = False
            self._outline_tick_id = None
            self._outline_token = 0
            # 初始 position 按窗口默认宽减去大纲宽给一个合理值：若从 0 起
            # （大纲在 end child 占满窗口），正文首帧只有 1px，写作模式会按
            # 该错误宽度缓存 size_request，之后真实宽度到来也未重算。
            win_w = window.get_default_size()[0] if window is not None else 1000
            if win_w <= 0:
                win_w = 1000
            self.outline_paned = Gtk.Paned(
                orientation=Gtk.Orientation.HORIZONTAL,
                position=max(0, win_w - width),
                hexpand=True,
                vexpand=True,
                css_classes=["outline-paned"],
            )
            # 大纲在右侧（end child）：position = 总宽 - 大纲宽，正文在左随窗口伸缩
            self.outline_paned.set_start_child(self.paned)
            self.outline_paned.set_end_child(self.outline_frame)
            self.outline_paned.set_resize_end_child(False)
            self.outline_paned.set_shrink_end_child(False)
            self.outline_paned.connect("notify::position", self._on_outline_width_changed)
            self.outline_paned.connect("notify::width", self._on_outline_paned_width)
            self.append(self.outline_paned)
        else:
            self.outline_paned = None
            self.append(self.paned)
        self._preview_timer: int | None = None
        self._scroll_anim_id: int | None = None
        self.set_mode(MODE_SOURCE, initial=True)

    # ------------------------------------------------------------------ 文档

    def load_document(self, doc_id: str, title: str, fmt: str, content: str, revision: int) -> None:
        self.doc_id = doc_id
        self.title = title
        self.format = fmt
        self.revision = revision
        self.dirty = False
        self.buffer.set_text(content)
        # set_text 会把 insert mark 留在文末：无存档游标时（新文档 / 首次打开）
        # 光标停在最底部，渲染完成钩子的光标跟随会把预览拉到文档末尾
        # （1.18.32 修复「打开文档预览跳到底」）。有存档时 _restore_cursor
        # 随后覆盖此位置。
        start = self.buffer.get_start_iter()
        self.buffer.place_cursor(start)
        self._folding.reset()
        self._apply_language()

    def snapshot_text(self) -> str:
        """全文（含已折叠内容）——保存/预览/统计/PDF 一律取这里。"""
        return self._folding.expand_text()

    def copy_as_utf8_text(self) -> str:
        """把当前选区（无选区则整篇）显式按 UTF-8 写入剪贴板，返回写入的文本。

        与 GTK 内置 Ctrl+C 的差别：内置复制提供裸 text/plain，GNOME Shell 剪贴板
        查看器等消费方按 Latin-1 解读时会把中文显示成 \\XX 转义；本方法显式提供
        UTF8_STRING 目标，逐字节保真。
        """
        buf = self.buffer
        bounds = buf.get_selection_bounds()
        if bounds:
            start, end = bounds
            text = buf.get_text(start, end, False)
        else:
            text = self.snapshot_text()
        set_clipboard_utf8(text)
        return text

    def set_format(self, fmt: str) -> None:
        if fmt != self.format:
            self.format = fmt
            self._lang_id = ""  # 手动切换格式后以 format 为准，避免旧关联路径的高亮残留
            self.dirty = True
            self.emit("edited")
        self._apply_language()
        if self.mode in (MODE_SPLIT, MODE_PREVIEW):
            self.refresh_preview()

    def _apply_language(self) -> None:
        manager = GtkSource.LanguageManager.get_default()
        # 路径推断优先，未关联路径时按文档 format 兜底（新建/切换格式也高亮）
        lang_id = self._lang_id or formats.lang_for_format(self.format)
        lang = manager.get_language(lang_id) if lang_id else None
        self.buffer.set_language(lang)
        # 折叠策略与语法高亮保持一致
        self._folding.set_language(lang_id if lang is not None else "")

    def set_language_for_path(self, path: str) -> None:
        """打开本机文件后按扩展名设置语法高亮（同时影响折叠策略）。"""
        ext = Path(path).suffix.lower()
        self._lang_id = LANG_BY_EXT.get(ext, "")
        self._apply_language()

    def set_base_uri(self, path: str) -> None:
        """关联本机文件后设置预览 base_uri（相对资源解析目录）。"""
        self._base_uri = Path(path).resolve().parent.as_uri() + "/"

    def set_scheme(self, dark: bool) -> None:
        scheme_manager = GtkSource.StyleSchemeManager.get_default()
        scheme = scheme_manager.get_scheme("Adwaita-dark" if dark else "Adwaita")
        if scheme is None:
            scheme = scheme_manager.get_scheme("classic")
        if scheme is not None:
            self.buffer.set_style_scheme(scheme)
        self._refresh_dim_colors()
        self.preview.set_dark(dark)
        if self.mode in (MODE_SPLIT, MODE_PREVIEW):
            self.refresh_preview()

    def _refresh_dim_colors(self) -> None:
        """按当前主题重算遮罩颜色（前景 0.32 透明度 + 背景 0.05 极淡雾面）。"""
        dark = Adw.StyleManager.get_default().get_dark()
        ok, fg = self.view.get_style_context().lookup_color("theme_fg_color")
        if not ok:
            fg = Gdk.RGBA()
            fg.parse("#ffffff" if dark else "#000000")
        faded = fg.copy()
        faded.alpha = 0.32
        scrim = fg.copy()
        scrim.alpha = 0.05
        self._dim_tag.set_property("foreground-rgba", faded)
        self._dim_tag.set_property("background-rgba", scrim)

    # ------------------------------------------------------------------ 编辑事件

    def _on_buffer_changed(self, _buffer) -> None:
        if self._dim_on:
            # 文本变了段落边界可能移动（回车分段/删空行并段）：置为待重算
            self._dim_sig = None
            self._schedule_dim()
        if self._folding.mutating:
            # 折叠/展开引起的变动：不标记 dirty、不触发保存；字数按全文重算
            self.emit("stats-changed")
            return
        self.dirty = True
        self.emit("edited")
        self.emit("stats-changed")
        self._schedule_preview_refresh()

    def _schedule_preview_refresh(self, delay_ms: int = 150) -> None:
        """实时预览：输入停止 150ms 后刷新（防抖，避免逐键整页重载）。"""
        if self.mode == MODE_SOURCE:
            return
        if self._preview_timer is not None:
            GLib.source_remove(self._preview_timer)
        self._preview_timer = GLib.timeout_add(delay_ms, self._preview_tick)

    def _preview_tick(self) -> bool:
        self._preview_timer = None
        if self.mode != MODE_SOURCE:
            self.refresh_preview()
        return False

    # ------------------------------------------------------------------ 模式

    def set_mode(self, mode: str, initial: bool = False) -> None:
        self.mode = mode
        if mode == MODE_SOURCE:
            self.source_box.set_visible(True)
            self.preview_box.set_visible(False)
        elif mode == MODE_PREVIEW:
            self.source_box.set_visible(False)
            self.preview_box.set_visible(True)
            self.refresh_preview()
        else:  # split
            self.source_box.set_visible(True)
            self.preview_box.set_visible(True)
            self.refresh_preview()
        if not initial and mode != MODE_PREVIEW:
            self.view.grab_focus()
        # 可见性切换后的首次宽度分配不触发 notify::width（实测），需补一次重算
        self._kick_writing_apply()

    # ------------------------------------------------------------------ 页内大纲栏

    # 与 window 外侧栏 dock 相同的 180ms ease-out 位移动画
    _OUTLINE_ANIM_MS = 180

    def _stop_outline_anim(self) -> None:
        if self._outline_tick_id is not None and self.outline_paned is not None:
            self.outline_paned.remove_tick_callback(self._outline_tick_id)
            self._outline_tick_id = None
        self._outline_animating = False

    def _outline_width_of(self) -> int:
        """大纲在 end child，实际宽度 = paned 总宽 - position。"""
        paned = self.outline_paned
        if paned is None:
            return 0
        return max(0, paned.get_width() - paned.get_position())

    def set_outline_width(self, width: int, *, animate: bool = False) -> None:
        """把本页大纲栏宽度设为 width（右侧布局换算成 position）。"""
        paned = self.outline_paned
        if paned is None:
            return
        width = max(0, int(width))
        if width > 0:
            self._outline_target = width
        total = paned.get_width()
        if total <= 0:
            self._outline_pending_width = width
            return
        if animate:
            self._animate_outline_to(width)
            return
        self._stop_outline_anim()
        paned.set_shrink_end_child(False)
        paned.set_position(max(0, total - width))
        if width <= 0 and self.outline_frame is not None:
            self.outline_frame.set_visible(False)

    def _animate_outline_to(self, width: int, *, from_zero: bool = False) -> None:
        """与外侧栏同款 180ms ease-out 位移动画，驱动右侧大纲栏宽度。

        大纲在 end child，故 position 由 total（宽 0）缓动到 total - width。
        动画期临时开 shrink_end_child=True 以允许 position 归零；仅展开时
        更新记忆宽度，收起终点 0 绝不覆盖上次拖拽出的宽度。
        """
        paned = self.outline_paned
        if paned is None:
            return
        self._stop_outline_anim()
        width = max(0, int(width))
        if width > 0:
            self._outline_target = width
        total = paned.get_width()
        if total <= 0:
            self._outline_pending_width = width
            return
        end = max(0, total - width)
        token = self._outline_token = self._outline_token + 1
        if from_zero:
            paned.set_shrink_end_child(True)
            paned.set_position(total)
        start = paned.get_position()
        if start == end:
            paned.set_shrink_end_child(False)
            if width <= 0 and self.outline_frame is not None:
                self.outline_frame.set_visible(False)
            return
        t0 = GLib.get_monotonic_time()  # 微秒；调用时记起点
        self._outline_animating = True
        paned.set_shrink_end_child(True)

        def tick(_widget, _clock) -> bool:
            if token != self._outline_token:
                return False  # 被更新一次动画取代
            now = GLib.get_monotonic_time()
            progress = min((now - t0) / 1000.0 / self._OUTLINE_ANIM_MS, 1.0)
            eased = 1.0 - (1.0 - progress) ** 3
            paned.set_position(int(start + (end - start) * eased))
            if progress >= 1.0:
                paned.set_position(end)
                paned.set_shrink_end_child(False)
                self._outline_tick_id = None
                self._outline_animating = False
                if width <= 0 and self.outline_frame is not None:
                    self.outline_frame.set_visible(False)
                return False
            return True

        self._outline_tick_id = paned.add_tick_callback(tick)

    def outline_visible(self) -> bool:
        """当前标签的页内大纲栏是否显示（与源码/分屏/预览模式无关，三模式全显）。"""
        return bool(self.outline_frame is not None and self.outline_frame.get_visible())

    def set_outline_visible(self, visible: bool, *, animate: bool = True) -> None:
        if self.outline_frame is None or self.outline_paned is None:
            return
        visible = bool(visible)
        if visible:
            self.outline_frame.set_visible(True)
            target = self._outline_target if self._outline_target > 0 else 240
            if animate:
                self._animate_outline_to(target, from_zero=True)
            else:
                self.set_outline_width(target)
        elif animate:
            self._animate_outline_to(0)  # 结束回调里再 set_visible(False)
        else:
            self.set_outline_width(0)

    def _apply_pending_outline_width(self) -> None:
        """等 Paned 拿到真实总宽后应用初始/待定大纲宽度（右侧布局需 total - width）。

        此前仅在 map 时应用一次，而 map 触发瞬间 Paned 宽度可能仍为 0，
        导致 position 停在 0、大纲占满整个窗口；改由 notify::width 兜底。
        """
        paned = self.outline_paned
        if paned is None or self._outline_pending_width is None:
            return
        total = paned.get_width()
        if total <= 0:
            return
        pending = self._outline_pending_width
        self._outline_pending_width = None
        self._outline_ready = True
        self.set_outline_width(pending)
        # 大纲宽度落定后正文区宽度随之变化，补一次写作模式宽度重算
        self._kick_writing_apply()

    def _on_outline_paned_width(self, _paned, _pspec) -> None:
        self._apply_pending_outline_width()

    def _retry_pending_outline_width(self) -> bool:
        """map 后首帧宽度可能为 0，短间隔重试直到拿到真实总宽（最多 30 次）。"""
        self._apply_pending_outline_width()
        if self._outline_pending_width is not None and self._outline_retries < 30:
            self._outline_retries += 1
            GLib.timeout_add(20, self._retry_pending_outline_width)
        return False

    def _on_outline_width_changed(self, _paned, _pspec) -> None:
        """拖拽页内大纲分隔条：把宽度同步给窗口的全局统一值。

        动画期与真实宽度分配前的 position 变化都不算用户拖拽；并排除
        position=0（大纲占满整窗）的异常读数，避免污染全局宽度记忆。
        """
        if (
            self._outline_animating
            or not self._outline_ready
            or self.window is None
            or self.outline_paned is None
        ):
            return
        total = self.outline_paned.get_width()
        width = self._outline_width_of()
        if total > 160 and 0 < width < total:
            self.window.set_outline_width(width, source=self)

    # ------------------------------------------------------------------ 写作模式

    def set_writing_width(self, pct: int) -> None:
        """设置写作模式宽度百分比（0 = 关闭，恢复铺满）。"""
        self._writing_pct = max(0, int(pct))
        self._apply_writing_width()

    def _apply_writing_width(self) -> None:
        self._apply_pane_width(
            self.source_box, self.source_scroller, self._write_pad_left,
            self._write_pad_right, key="_writing_state_src",
        )
        self._apply_pane_width(
            self.preview_box, self.preview, self._preview_pad_left,
            self._preview_pad_right, key="_writing_state_prev",
        )

    def _apply_pane_width(
        self, pane: Gtk.Box, child: Gtk.Widget,
        pad_left: Gtk.Box, pad_right: Gtk.Box, *, key: str,
    ) -> None:
        viewport_w = pane.get_width()
        if viewport_w <= 0:
            # 尚未布局：不缓存无效状态，等 map / 宽度变化时重算
            setattr(self, key, None)
            return
        target = writing_target_width(viewport_w, self._writing_pct)
        state = (target <= 0, target)
        if state == getattr(self, key):
            return
        setattr(self, key, state)
        on = target > 0
        pad_left.set_visible(on)
        pad_right.set_visible(on)
        if not on:
            # 关闭：子区铺满编辑区，与原行为一致
            child.set_hexpand(True)
            child.set_size_request(-1, -1)
            return
        child.set_hexpand(False)
        child.set_size_request(target, -1)

    def _on_source_width_changed(self, *_args) -> None:
        """编辑/预览区宽度变化（窗口缩放 / 拖拽分屏）时按比例重算；延迟到 idle 避免布局中重排。"""
        if self._writing_pct <= 0 or self._writing_idle is not None:
            return
        self._writing_idle = GLib.idle_add(self._apply_writing_idle)

    def _kick_writing_apply(self, *_args) -> None:
        """模式切换 / map 后补一次重算：首次宽度分配可能不触发 notify::width。"""
        if self._writing_pct <= 0 or self._writing_idle is not None:
            return
        self._writing_idle = GLib.timeout_add(20, self._apply_writing_idle)

    def _on_page_mapped(self, *_args) -> None:
        """页面首次显示：此时才有真实宽度（新标签在未布局时设置会被跳过的补偿）。"""
        self._kick_writing_apply()
        # 页内大纲栏在右侧，position = 总宽 - 大纲宽，须等拿到真实总宽后应用
        self._retry_pending_outline_width()

    def _apply_writing_idle(self) -> bool:
        self._writing_idle = None
        self._apply_writing_width()
        # 可见区域还没拿到有效分配（刚显示，视口宽为 0）：再等一帧重试
        pending = (self.source_box.get_visible() and self._writing_state_src is None) or (
            self.preview_box.get_visible() and self._writing_state_prev is None
        )
        if pending and self._writing_retries < 30:
            self._writing_retries += 1
            self._writing_idle = GLib.timeout_add(20, self._apply_writing_idle)
        return False

    # ------------------------------------------------------------------ 打字机模式

    def set_typewriter(self, on: bool) -> None:
        """打字机模式：光标所在行固定在视口 _typewriter_yalign% 处（滚动跟随）。

        用 scroll_to_mark(use_align=True, yalign=...) 而不是 scroll_mark_onscreen：
        后者只保证「可见」不做对齐（写作模式回归实测，底差恰为 bottom-margin）。
        头尾由 API 自动钳制，不会把文档滚出界。
        """
        self._typewriter = bool(on)
        if self._typewriter:
            self._schedule_typewriter()

    def set_typewriter_align(self, pct: int) -> None:
        """光标行目标位置：视口高度的百分比（50 = 居中，33 ≈ SoloMD 的 1/3 处）。"""
        self._typewriter_yalign = min(90, max(10, int(pct)))
        if self._typewriter:
            self._schedule_typewriter()

    def _on_cursor_moved(self, *_args) -> None:
        self._tw_retries = 0
        self.emit("cursor-moved")
        if self._typewriter:
            self._schedule_typewriter()
        if self._dim_on:
            self._schedule_dim()
        self._schedule_cursor_sync()

    def _on_mark_set(self, _buf, _iter, mark) -> None:
        """insert / selection_bound 标记变化 → 通知状态栏刷新选区统计。"""
        if mark in (self.buffer.get_insert(), self.buffer.get_selection_bound()):
            self.emit("selection-changed")

    def _schedule_typewriter(self) -> None:
        if self._typewriter_idle is not None:
            return  # 已排队：连续打字合并为一帧（与写作模式同一 idle 短路写法）
        self._typewriter_idle = GLib.idle_add(self._typewriter_tick)

    def _typewriter_tick(self) -> bool:
        self._typewriter_idle = None
        if not self._typewriter or not self.view.get_mapped():
            return False
        if self.buffer.get_has_selection():
            # 拖选抑制：插入点在选区端点，逐次居中会上下抖动
            return False
        if self._folding.mutating:
            # 折叠/展开引起的重排与重选区：跳过本次，避免把上下文滚走
            return False
        target = self._typewriter_yalign / 100.0
        self.view.scroll_to_mark(
            self.buffer.get_insert(), 0.0, True, 0.0, target
        )
        # 远距离跳转或刚换文本时，目标行可能落在尚未校验的布局区：GTK 第一拍
        # 只按「确保可见」滚（探针实测：伪对齐 → 后续校验把视口推离目标行）。
        # 布局校验完成后 y 才真实，补滚对齐直到收敛（上限 3 拍；钳制态会自然停）。
        err = self._typewriter_alignment_error(target)
        if err is not None and err > 2.0 and self._tw_retries < 3:
            self._tw_retries += 1
            self._schedule_typewriter()
        else:
            self._tw_retries = 0
        return False

    def _typewriter_alignment_error(self, target: float) -> float | None:
        """光标行中心与视口 target×page_size 处的距离（px）；无法测量时 None。"""
        adj = self.source_scroller.get_vadjustment()
        ps = adj.get_page_size()
        if ps <= 0:
            return None
        it = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        line_y, line_h = self.view.get_line_yrange(it)
        if line_h <= 0:
            return None
        _wx, wy = self.view.buffer_to_window_coords(Gtk.TextWindowType.TEXT, 0, line_y)
        # wy 是视口相对坐标（不含 adj.value），探针实证
        return abs((wy + line_h / 2) - target * ps)

    def set_highlight_current_line(self, on: bool) -> None:
        """当前行高亮开关：GtkSourceView 内置能力，明暗配色由样式方案提供。"""
        self.view.set_highlight_current_line(bool(on))

    def set_paragraph_dim(self, on: bool) -> None:
        """行遮罩开关。与打字机滚动相互独立，可只遮罩不滚动。

        TextTag 随文本移动自动跟随；光标换行或文本变更时经 idle 重算一次。
        """
        self._dim_on = bool(on)
        self._dim_sig = None
        if self._dim_on:
            self._schedule_dim()
        else:
            self._clear_dim()

    def has_paragraph_dim(self) -> bool:
        return self._dim_on

    def _schedule_dim(self) -> None:
        if self._dim_idle is not None:
            return
        self._dim_idle = GLib.idle_add(self._dim_tick)

    def _dim_tick(self) -> bool:
        self._dim_idle = None
        if not self._dim_on:
            return False
        if self.buffer.get_has_selection():
            # 选区期间暂停刷新，避免遮罩与选区高亮打架（保持上一次状态）
            return False
        if self._folding.mutating:
            return False
        cursor_line = self.buffer.get_iter_at_mark(self.buffer.get_insert()).get_line()
        text = self.buffer.get_text(*self.buffer.get_bounds(), True)
        bounds = line_dim_bounds(text.split("\n"), cursor_line)
        if bounds == self._dim_sig:
            return False
        self._dim_sig = bounds
        self._paint_dim(*bounds)
        return False

    def _paint_dim(self, start: int, end: int) -> None:
        """把遮罩 tag 应用到 [0, start) 与 [end, 文档末尾)，当前行保持清晰。"""
        buf = self.buffer
        buf.remove_tag(self._dim_tag, *buf.get_bounds())
        if start > 0:
            _ok, it = buf.get_iter_at_line(start)
            buf.apply_tag(self._dim_tag, buf.get_start_iter(), it)
        if end < buf.get_line_count():
            _ok, it = buf.get_iter_at_line(end)
            buf.apply_tag(self._dim_tag, it, buf.get_end_iter())

    def _clear_dim(self) -> None:
        self._dim_sig = None
        self.buffer.remove_tag(self._dim_tag, *self.buffer.get_bounds())

    def refresh_preview(self, force: bool = False) -> None:
        if self.mode == MODE_SOURCE:
            return
        # 滚动同步覆盖所有支持的格式（1.18.31 用户拍板放宽）：md/html 用
        # 标题锚点，txt 无标题走比例兜底。md/html 文档重渲染前重建标题锚点
        if self.mode == MODE_SPLIT and self.format in ("md", "html"):
            self._sync_rebuild_headings()
        self.preview.render(
            self.snapshot_text(), self.format, force=force,
            base_uri=self._base_uri or None,
        )

    # ------------------------------------------------------------------ 分屏滚动同步（全格式）

    def _sync_rebuild_headings(self) -> None:
        text = self.snapshot_text()
        if self.format == "md":
            self._sync_headings = outline_mod.parse_headings(text)
        elif self.format == "html":
            self._sync_headings = outline_mod.parse_html_headings(text)
        else:
            self._sync_headings = []

    def _sync_blocked(self) -> bool:
        """折叠活动期间 buffer 行号 ≠ 快照行号，映射失真：同步跳过。"""
        return self._folding.has_folds()

    def set_scroll_sync(self, on: bool) -> None:
        """开关分屏滚动同步（含光标跟随）；关闭时清除在途回声抑制与排队 idle。"""
        self._scroll_sync_on = bool(on)
        if not self._scroll_sync_on:
            self._src_echo.clear()
            self._prev_echo.clear()
            for key in ("_sync_idle", "_cursor_sync_idle"):
                sid = getattr(self, key, None)
                if sid is not None:
                    try:
                        GLib.source_remove(sid)
                    except Exception:  # noqa: BLE001 - idle 已执行时忽略
                        pass
                    setattr(self, key, None)

    def set_code_block_wrap(self, on: bool) -> None:
        """代码块自动换行全局默认 → 预览面板（1.18.43）。"""
        self.preview.set_code_block_wrap(on)

    def _sync_src_ys(self) -> list[float]:
        """编辑器侧锚点表：每条标题行的视口 y 像素（升序）。

        每次同步现算（GtkTextBtree O(log n)/条，111 条标题实测无感），
        不做缓存以免漏失效。
        """
        buf = self.buffer
        total = buf.get_line_count()
        it = buf.get_start_iter()
        ys: list[float] = []
        for heading in self._sync_headings:
            if heading.line - 1 >= total:
                break
            it.set_line(heading.line - 1)
            y, _h = self.view.get_line_yrange(it)
            ys.append(float(y))
        return ys

    def _now(self) -> float:
        return GLib.get_monotonic_time() / 1_000_000.0

    def _on_src_scrolled(self, *_args) -> None:
        """源码视口滚动（编辑 → 预览方向入口）。"""
        if not self._scroll_sync_on or self.mode != MODE_SPLIT:
            return
        value = self._vadj.get_value()
        if self._src_echo.hit(value, self._now()):
            return  # 程序性滚动的回声：吞掉（命中目标时已解除抑制）
        if self._sync_idle is not None:
            return  # 已排队，滚动帧合并为一拍
        self._sync_idle = GLib.idle_add(self._sync_src_tick)

    def _sync_src_tick(self) -> bool:
        self._sync_idle = None
        self._sync_src_now()
        return False

    def _sync_src_now(self) -> None:
        """源码滚动位置 → 预览：段内线性插值连续跟随（1.18.32）。

        旧实现按「视口顶端标题序号」整段 scrollIntoView，段内不动、
        跨段跳变；现在把源码位置在相邻标题锚点间的进度原样映到预览
        对应锚点区间，滚动全程连续。
        """
        if not self._scroll_sync_on or self.mode != MODE_SPLIT or self._sync_blocked():
            return
        now = self._now()
        adj = self._vadj
        value = adj.get_value()
        span = adj.get_upper() - adj.get_page_size()
        ys = self._sync_src_ys()
        if ys:
            pos = scrollsync.section_progress(ys, value, span)
            if pos is not None:
                self._prev_echo.arm(float(pos[0]), now)
                self.preview.scroll_to_anchor_pos(pos[0], pos[1])
        elif not self._sync_headings and span > 0:
            frac = scrollsync.editor_fraction(value, adj.get_upper(), adj.get_page_size())
            self._prev_echo.arm(frac, now, frac=True)
            self.preview.scroll_to_fraction(frac)

    def _on_preview_rendered(self, *_args) -> None:
        """预览重渲染完成：按光标所在行重新对齐（打字纠偏 + 启动定位）。

        1.18.31 起光标跟随是编辑→预览的主驱动：渲染完成后按光标行
        重对齐，比旧「按视口顶端重对齐」更贴合用户位置——视口顶端
        映射在光标不在顶端时（如启动恢复到长文档中段）会把预览拉回
        文档头部（实测复现）。
        """
        if not self._scroll_sync_on or self.mode != MODE_SPLIT:
            return
        # 渲染刚落定、restore-scroll 的 JS 尚未排队完：错一拍再对齐
        GLib.idle_add(self._cursor_sync_tick)

    def _on_preview_scrolled(self, idx: int, prog: float, frac: float) -> None:
        """预览滚动上报（预览 → 编辑方向入口）。全格式生效。

        idx/prog 是预览侧按其 DOM 标题锚点算出的「区段 + 段内进度」，
        用编辑器锚点表做逆映射得到源码目标位置。
        """
        if not self._scroll_sync_on or self.mode != MODE_SPLIT:
            return
        now = self._now()
        value = frac if self._prev_echo.frac else float(idx)
        if self._prev_echo.hit(value, now):
            return
        adj = self._vadj
        span = adj.get_upper() - adj.get_page_size()
        if self._sync_blocked() or not self._sync_headings:
            if self._sync_headings:
                return  # 有标题表但折叠中：不动源码
            # 无标题文档：比例对齐源码视口
            if span <= 0:
                return
            target = frac * span
            self._src_echo.arm(target, now)
            adj.set_value(target)
            return
        ys = self._sync_src_ys()
        if not ys:
            return
        target = scrollsync.anchor_target(ys, idx, prog, span)
        self._src_echo.arm(target, now)
        adj.set_value(min(max(0.0, target), span))

    def _schedule_cursor_sync(self) -> None:
        """光标移动 → 预览跟随（1.18.31 用户要求修复「移动光标预览不跟进」）。

        idle 合并连续光标事件（打字/方向键逐格移动只对齐一拍）。
        """
        if self._cursor_sync_idle is not None:
            return
        self._cursor_sync_idle = GLib.idle_add(self._cursor_sync_tick)

    def _cursor_sync_tick(self) -> bool:
        self._cursor_sync_idle = None
        self._sync_cursor_now()
        return False

    def _sync_cursor_now(self) -> None:
        """按光标位置连续驱动预览跟随（1.18.32 插值映射）。

        不做去重：预览位置随时可能被用户滚动/重置移走，「上次请求的
        锚点」不能代表预览当前位置；插值目标是位置的确定函数，重复
        调用幂等。光标在首个标题之前走 (-1, prog) 区段（映射到预览
        文档头与首锚点之间），不再是无动作死区。
        """
        if not self._scroll_sync_on or self.mode != MODE_SPLIT or self._sync_blocked():
            return
        now = self._now()
        adj = self._vadj
        span = adj.get_upper() - adj.get_page_size()
        it = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        y, _h = self.view.get_line_yrange(it)
        ys = self._sync_src_ys()
        if ys:
            pos = scrollsync.section_progress(ys, y, span)
            if pos is not None:
                self._prev_echo.arm(float(pos[0]), now)
                self.preview.scroll_to_anchor_pos(pos[0], pos[1])
        elif not self._sync_headings:
            # 无标题文档（txt / 无标题 md、html）：按光标所在视口比例兜底
            if span <= 0:
                return
            frac = scrollsync.editor_fraction(adj.get_value(), adj.get_upper(), adj.get_page_size())
            self._prev_echo.arm(frac, now, frac=True)
            self.preview.scroll_to_fraction(frac)

    # ------------------------------------------------------------------ 查找替换

    def _build_search_bar(self) -> None:
        # 只用 Gtk.SearchBar 自己的 search-mode 控制展开，不再套 Gtk.Revealer。
        # SearchBar 在 search_mode=False 时子控件高度恒为 0，外层 Revealer 即便
        # reveal_child=True 也只是"打开了一个 0 高度的盒子"，界面毫无变化。
        self._syncing_hide = False
        bar = Gtk.SearchBar()
        self.search_bar = bar
        bar.set_show_close_button(True)
        bar.connect("notify::search-mode-enabled", self._on_search_mode_changed)

        self.search_entry = Gtk.SearchEntry(
            placeholder_text="查找（支持正则）", hexpand=True
        )
        self.search_entry.connect("search-changed", self._on_search_text_changed)
        self.search_entry.connect("activate", lambda *_: self.find_next())
        self.search_entry.connect("stop-search", lambda *_: self.hide_search())

        prev_btn = Gtk.Button(icon_name="go-up-symbolic", tooltip_text="上一个（Shift+Enter）")
        prev_btn.connect("clicked", lambda *_: self.find_prev())
        next_btn = Gtk.Button(icon_name="go-down-symbolic", tooltip_text="下一个（Enter）")
        next_btn.connect("clicked", lambda *_: self.find_next())

        case_toggle = Gtk.CheckButton(label="区分大小写")
        case_toggle.connect("toggled", self._on_case_toggled)
        self.case_toggle = case_toggle
        regex_toggle = Gtk.CheckButton(label="正则")
        regex_toggle.connect("toggled", self._on_regex_toggled)
        self.regex_toggle = regex_toggle
        # 「转义」：把 \n \t \r \\ \xHH \uHHHH 当控制字符。默认关闭——
        # 本应用常用来贴路径/日志，默认解码会把 C:\temp 变成制表符。
        self.escape_toggle = Gtk.CheckButton(
            label="转义",
            tooltip_text="非正则模式下把 \\n \\t \\r \\\\ \\xHH \\uHHHH 当控制字符"
                         "（查找与替换都生效）；正则模式本身已支持这些转义与反向引用",
        )
        self.escape_toggle.connect("toggled", self._on_escape_toggled)

        row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row1.append(self.search_entry)
        row1.append(prev_btn)
        row1.append(next_btn)
        row1.append(case_toggle)
        row1.append(regex_toggle)
        row1.append(self.escape_toggle)

        self.replace_entry = Gtk.Entry(placeholder_text="替换为", hexpand=True)
        replace_btn = Gtk.Button(label="替换")
        replace_btn.connect("clicked", lambda *_: self.replace_current())
        replace_all_btn = Gtk.Button(label="全部替换")
        replace_all_btn.connect("clicked", lambda *_: self.replace_all())
        # 「仅选区」：全部替换只处理完全落在选区内的匹配。打开面板时若为
        # 多行选区则默认勾上（显式开关，不做隐式推断）。
        self.replace_sel_toggle = Gtk.CheckButton(label="仅选区", tooltip_text="全部替换只作用于当前选区")

        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row2.append(self.replace_entry)
        row2.append(replace_btn)
        row2.append(replace_all_btn)
        row2.append(self.replace_sel_toggle)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        inner.append(row1)
        inner.append(row2)
        bar.set_child(inner)
        # 把 entry 与 SearchBar 绑定：SearchBar 才知道"输入到哪个框"、
        # 也才不会报 "does not have an entry connected to it"
        bar.connect_entry(self.search_entry)
        # 标准接线：源码视图聚焦时，直接键入即查找、Esc 关闭
        bar.set_key_capture_widget(self.view)

        self.match_label = Gtk.Label(css_classes=["dim-label"])

    def _on_search_mode_changed(self, bar, _pspec) -> None:
        # 用户点关闭按钮 / 按 Esc 时 SearchBar 自己把 search_mode 置 False，
        # 这里同步清理高亮并交还焦点；自身调用 hide_search 时用标志避免递归。
        if not bar.get_search_mode() and not self._syncing_hide:
            self.hide_search()

    def show_search(self, replace: bool = False) -> None:
        self._folding.unfold_all()
        self.search_bar.set_search_mode(True)
        self.search_entry.grab_focus()
        selected = self._selected_text()
        if selected:
            self.search_entry.set_text(selected)
        self.search_entry.select_region(0, -1)
        if replace:
            # 多行选区 → 默认「仅选区」；否则回退整篇语义（显式且可改）
            sels = self._selection_iters()
            if sels[0] is not None and sels[0].get_line() != sels[1].get_line():
                self.replace_sel_toggle.set_active(True)
            else:
                self.replace_sel_toggle.set_active(False)
        GLib.idle_add(lambda: (self.replace_entry.set_visible(replace), False)[1])

    def hide_search(self) -> None:
        if self.search_bar.get_search_mode():
            self._syncing_hide = True
            try:
                self.search_bar.set_search_mode(False)
            finally:
                self._syncing_hide = False
        self.search_settings.set_search_text("")
        self.view.grab_focus()

    def goto_line(self, line_no: int, column: int = 0, length: int = 0) -> None:
        """光标移到指定行（1 基）并滚动到可见——目录搜索的结果跳转用。

        `column` 是行内偏移（0 基），`length` 是命中文本长度；给出后会把关键词
        整段选中，用户一眼就能看到命中的是哪几个字（跨行命中则跨行选中）。
        """
        self._folding.unfold_all()
        last = max(0, self.buffer.get_line_count() - 1)
        index = min(max(0, line_no - 1), last)
        it = self.buffer.get_start_iter()
        it.set_line(index)
        # 列号收敛到行尾：拼错的列号不应该把光标推到下一行
        line_end = it.copy()
        if not line_end.ends_line():
            line_end.forward_to_line_end()
        offset = max(0, min(column, line_end.get_line_offset()))
        start = it.copy()
        if offset:
            start.forward_chars(offset)
        self.buffer.place_cursor(start)
        if length > 0:
            end = start.copy()
            end.forward_chars(length)
            if end.get_offset() > start.get_offset():
                self.buffer.select_range(start, end)
        self.view.scroll_to_iter(start, 0.15, True, 0.5, 0.5)
        self.view.grab_focus()

    # ------------------------------------------------------------------ 光标位置

    def cursor_position(self) -> tuple[int, int]:
        """当前光标 (行, 列)，行号 1 基——用于退出/切换标签时记住进度。"""
        it = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        return it.get_line() + 1, it.get_line_offset()

    def place_cursor_at(self, line_no: int, column: int = 0, *, scroll: bool = True) -> None:
        """恢复光标位置：不抢焦点、不改内容，行号 1 基（越界自动收敛）。"""
        last = max(0, self.buffer.get_line_count() - 1)
        index = min(max(0, line_no - 1), last)
        # GTK 4.22 的 get_iter_at_line() 通过 Python 暴露为 (ok, iter) 元组，
        # 这里统一用 start_iter + set_line 拿到可写的 iter，避免解包差异。
        line_end = self.buffer.get_start_iter()
        line_end.set_line(index)
        line_end.forward_to_line_end()
        target = self.buffer.get_start_iter()
        target.set_line(index)
        target.forward_chars(max(0, min(column, line_end.get_line_offset())))
        self.buffer.place_cursor(target)
        if scroll:
            # 等布局完成再滚动，否则视图尚未分配高度，滚动会被丢弃
            GLib.idle_add(self._scroll_to_cursor_idle)

    def _scroll_to_cursor_idle(self) -> bool:
        self.view.scroll_to_mark(self.buffer.get_insert(), 0.0, True, 0.0, 0.3)
        return False

    def scroll_to_top(self) -> None:
        """平滑滚动回文档顶部（约 300ms ease-out）：仅移动视口，
        不改光标/选区、不抢焦点；预览侧走 behavior:'smooth' 同步滚动。"""
        adj = self.source_scroller.get_vadjustment()
        start = adj.get_value()
        self._cancel_scroll_anim()
        if start <= 1.0:
            adj.set_value(0.0)
        else:
            self._animate_vadjustment(adj, start, 0.0, 300)
        if self.preview_box.get_visible():
            self.preview.scroll_to_top()

    def _animate_vadjustment(self, adj, start: float, target: float, ms: int) -> None:
        """用 16ms 步进定时器对 vadjustment 做 ease-out cubic 补间。"""
        state = {"t0": -1.0, "start": start}

        def step() -> bool:
            try:
                now = GLib.get_monotonic_time() / 1000.0
                if state["t0"] < 0:
                    state["t0"] = now
                t = min(1.0, (now - state["t0"]) / ms)
                v = state["start"] + (target - state["start"]) * (1.0 - (1.0 - t) ** 3)
                adj.set_value(v)
                if t >= 1.0:
                    self._scroll_anim_id = None
                    return False
                return True
            except Exception:
                self._scroll_anim_id = None
                return False

        self._scroll_anim_id = GLib.timeout_add(16, step)

    def _cancel_scroll_anim(self) -> None:
        if self._scroll_anim_id is not None:
            GLib.source_remove(self._scroll_anim_id)
            self._scroll_anim_id = None

    def _selected_text(self) -> str:
        start, end = self._selection_iters()
        if start is None:
            return ""
        return self.buffer.get_text(start, end, False)

    def _selection_iters(self):
        """GTK 4.22 起需通过 insert/selection_bound 标记取选区。"""
        buf = self.buffer
        insert = buf.get_iter_at_mark(buf.get_insert())
        bound = buf.get_iter_at_mark(buf.get_selection_bound())
        if insert.get_offset() == bound.get_offset():
            return None, None
        if insert.get_offset() <= bound.get_offset():
            return insert, bound
        return bound, insert

    def _escape_enabled(self) -> bool:
        return self.escape_toggle.get_active()

    def _search_pattern(self) -> str:
        """送进 SearchSettings 的查找串。

        正则模式下不解码：PCRE 本身把 `\\n` 当换行（已实测），再解码会把
        `\\\\n`（字面反斜杠 n）破坏成换行。仅非正则模式需要把转义变成字面字符。
        """
        raw = self.search_entry.get_text()
        if self._escape_enabled() and not self.search_settings.get_regex_enabled():
            return escapecodec.decode(raw)
        return raw

    def _replacement_text(self) -> str:
        """送进 SearchContext.replace()（单个替换）的替换串。

        正则模式：原样交上游。实测 `replace()` 自己会展开 `\\n` `\\t` `\\\\`
        与 `\\1`–`\\9` / `\\0`，此处再解码会二次解释（`\\\\n` 会被错当成换行）。
        非正则模式：上游按字面插入，故由本模块解码（开关打开时）。
        """
        raw = self.replace_entry.get_text()
        if self._escape_enabled() and not self.search_settings.get_regex_enabled():
            return escapecodec.decode(raw)
        return raw

    def _bulk_replacement_text(self) -> str:
        """送进 SearchContext.replace_all()（批量替换）的替换串。

        与单个替换不同：实测 `replace_all()` **只展开 `\\1`–`\\9` / `\\0`，
        不展开 `\\n` `\\t` `\\\\`**（同一库两条路径语义不一致）。因此正则模式下
        也必须先由本模块解码转义；反向引用原样留给上游展开。
        """
        raw = self.replace_entry.get_text()
        if self.search_settings.get_regex_enabled() or self._escape_enabled():
            return escapecodec.decode(raw)
        return raw

    def _on_search_text_changed(self, entry) -> None:
        self.search_settings.set_search_text(self._search_pattern())

    def _on_case_toggled(self, toggle) -> None:
        self.search_settings.set_case_sensitive(toggle.get_active())

    def _on_regex_toggled(self, toggle) -> None:
        self.search_settings.set_regex_enabled(toggle.get_active())
        # 解码条件依赖正则开关（见 _search_pattern），必须重放查找串
        self.search_settings.set_search_text(self._search_pattern())

    def _on_escape_toggled(self, toggle) -> None:
        self.search_settings.set_search_text(self._search_pattern())

    def _select(self, start, end) -> None:
        self.buffer.select_range(start, end)
        self.view.scroll_to_iter(end, 0.0, False, 0.5, 0.5)

    def find_next(self) -> None:
        self._find(forward=True)

    def find_prev(self) -> None:
        self._find(forward=False)

    def _find(self, forward: bool) -> None:
        if not self.search_settings.get_search_text():
            return
        start, end = self._selection_iters()
        anchor = end if (forward and end is not None) else (
            start if (not forward and start is not None) else self.buffer.get_start_iter()
        )
        if forward:
            found, s, e, wrapped = self.search_context.forward(anchor)
        else:
            found, s, e, wrapped = self.search_context.backward(anchor)
        if found:
            self._select(s, e)

    def replace_current(self) -> None:
        start, end = self._selection_iters()
        if start is None:
            self._find(forward=True)
            start, end = self._selection_iters()
            if start is None:
                return
        text = self._replacement_text()
        self.search_context.replace(start, end, text, -1)
        self._find(forward=True)

    def replace_all(self) -> None:
        """全部替换：整篇或仅选区。

        实测（GSV 5.18.0）上游三条路径语义不一致：`replace()` 展开转义与反向
        引用，`replace_all()` 只展开反向引用、不展开转义；而逐处调用 `replace()`
        是二次复杂度（3000 处匹配 22 s，`replace_all()` 仅 0.02 s）。
        故：替换串先由 escapecodec 解码，再整体交给 `replace_all()`；选区替换
        把选区文本搬进临时缓冲区复用同一路径，不逐处 `replace()`。
        """
        text = self._bulk_replacement_text()
        if self.replace_sel_toggle.get_active():
            sels = self._selection_iters()
            if sels[0] is None or sels[0].equal(sels[1]):
                self.emit("request-toast", "「仅选区」需要先选中一段内容")
                return
            n, lo, hi = self._replace_in_bounds(text, sels)
            buf = self.buffer
            if n:
                # 重新选中修改区域，方便连续操作
                buf.select_range(buf.get_iter_at_offset(lo), buf.get_iter_at_offset(hi))
            self.emit("request-toast", f"已在选区内替换 {n} 处")
            return

        n = self._replace_in_document(text)
        self.emit("request-toast", f"整篇替换 {n} 处")

    def _make_context(self, target):
        """在 target 缓冲区上建一个与当前查找设置一致的 SearchContext。"""
        settings = GtkSource.SearchSettings(
            case_sensitive=self.search_settings.get_case_sensitive(),
            wrap_around=False,
            regex_enabled=self.search_settings.get_regex_enabled(),
        )
        settings.set_search_text(self.search_settings.get_search_text())
        return GtkSource.SearchContext.new(target, settings)

    def _replace_in_document(self, text: str) -> int:
        """整篇替换：在脱离视图的临时缓冲区里完成，再一次性写回。

        必须离开视图：`replace_all()` 内部逐处修改缓冲区，每改一次都触发一次
        重高亮，实测 3000 处匹配在已挂载视图的缓冲区上耗时 52 s、在裸缓冲区
        上 0.02 s。写回用单次 set_text（一次 user action = 一步撤销），并恢复
        光标位置。
        """
        buf = self.buffer
        full = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)

        tmp = GtkSource.Buffer()
        tmp.set_text(full, -1)
        tmp_context = self._make_context(tmp)
        count = self._count_matches(tmp_context, tmp)
        if not count:
            return 0

        tmp_context.replace_all(text, -1)
        new_text = tmp.get_text(tmp.get_start_iter(), tmp.get_end_iter(), False)
        keep = buf.get_iter_at_mark(buf.get_insert()).get_offset()
        buf.begin_user_action()
        try:
            buf.set_text(new_text, -1)
            buf.place_cursor(buf.get_iter_at_offset(min(keep, buf.get_char_count())))
        finally:
            buf.end_user_action()
        return count

    @staticmethod
    def _count_matches(context, target) -> int:
        """统计匹配处数（只数不改，线性）。零宽匹配前进一格推进，避免原地循环。"""
        pos = target.get_start_iter()
        count = 0
        while True:
            found, start, end, wrapped = context.forward(pos)
            if not found or wrapped:
                break
            count += 1
            if start.get_offset() == end.get_offset():
                if end.get_offset() >= target.get_char_count():
                    break
                pos = target.get_iter_at_offset(end.get_offset() + 1)
            else:
                pos = end
        return count

    def _replace_in_bounds(self, text: str, bounds) -> tuple[int, int, int]:
        """在 bounds 内替换（完全落在范围内才算），返回 (处数, 新起, 新止)。

        选区文本搬进临时缓冲区，用同一套 SearchSettings 跑 `replace_all()`：
        线性、与整篇替换同语义；正则的锚点/环视天然只看选区内部，跨界匹配不会
        命中。整段替换包进单一 user action（一步撤销）。
        """
        buf = self.buffer
        lo, hi = bounds[0].get_offset(), bounds[1].get_offset()
        segment = buf.get_text(bounds[0], bounds[1], False)

        tmp = GtkSource.Buffer()
        tmp.set_text(segment, -1)
        tmp_context = self._make_context(tmp)

        count = self._count_matches(tmp_context, tmp)
        if not count:
            return 0, lo, hi

        tmp_context.replace_all(text, -1)
        new_segment = tmp.get_text(tmp.get_start_iter(), tmp.get_end_iter(), False)
        buf.begin_user_action()
        try:
            buf.delete(bounds[0], bounds[1])
            buf.insert(buf.get_iter_at_offset(lo), new_segment)
        finally:
            buf.end_user_action()
        return count, lo, lo + len(new_segment)

    # ------------------------------------------------------------------ 片段

    def trigger_language(self) -> str:
        """当前文档用于触发词展开的语言 id（无对应表时返回空串）。"""
        lang_id = self._lang_id or formats.lang_for_format(self.format)
        return "js" if lang_id == "typescript" else lang_id

    def insert_snippet(self, template: str, *, title: str | None = None) -> None:
        """插入一条模板：整段合并为一次撤销，光标按 `{{cursor}}` 落位。"""
        self.buffer.begin_user_action()
        try:
            self._delete_selection()
            self._insert_template(template, title)
        finally:
            self.buffer.end_user_action()
        self.view.grab_focus()

    def _delete_selection(self) -> None:
        start, end = self._selection_iters()
        if start is not None:
            self.buffer.delete(start, end)

    # ------------------------------------------------------------------ 行操作

    def _selection_lines(self) -> tuple[int, int] | None:
        """选区覆盖的整行范围 [start_line, end_line]（0 基）。

        末行若选区停在行首（offset 0），该行不计入——与主流编辑器一致：
        从上一行行尾拖到下一行行首，不应把下一行整行带上。
        无选区返回 None。
        """
        start, end = self._selection_iters()
        if start is None:
            return None
        start_line = start.get_line()
        end_line = end.get_line()
        if end.get_line_offset() == 0 and end_line > start_line:
            end_line -= 1
        return start_line, end_line

    def _line_span(self, op: str, line_count: int) -> tuple[int, int]:
        """行操作作用范围：批量类（去重 / 删空行 / 排序）无选区时作用于全文。"""
        span = self._selection_lines()
        if span is not None:
            return span
        insert = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        line = insert.get_line()
        if op in ("dedup", "blank", "sort", "add-line-numbers", "strip-lines"):
            return 0, max(0, line_count - 1)
        return line, line

    def _replace_lines(
        self, new_lines: list[str], cursor_line: int, *, trailing_nl: bool
    ) -> None:
        """把缓冲区改为 new_lines：仅替换首尾公共前后缀之间的最小差异区间。

        整篇 delete + insert 会让 GtkSourceView 重置整屏语法高亮与布局，表现为
        「重复此行」等局部操作闪动；最小差异替换不碰未改动的行，且包进单一
        user action（一步撤销，不用不可逆的 set_text）。
        """
        buf = self.buffer
        old = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        new = "\n".join(new_lines) + ("\n" if trailing_nl else "")
        prefix = 0
        limit = min(len(old), len(new))
        while prefix < limit and old[prefix] == new[prefix]:
            prefix += 1
        suffix = 0
        while (
            suffix < limit - prefix
            and old[len(old) - 1 - suffix] == new[len(new) - 1 - suffix]
        ):
            suffix += 1
        old_cursor_line = buf.get_iter_at_mark(buf.get_insert()).get_line()
        buf.begin_user_action()
        try:
            start = buf.get_iter_at_offset(prefix)
            end = buf.get_iter_at_offset(len(old) - suffix)
            buf.delete(start, end)
            buf.insert(buf.get_iter_at_offset(prefix), new[prefix : len(new) - suffix])
        finally:
            buf.end_user_action()
        target = buf.get_start_iter()
        target.set_line(min(cursor_line, max(0, len(new_lines) - 1)))
        buf.place_cursor(target)
        # 光标行未变时不强制对齐视口（避免原地操作引发滚动跳动）
        if target.get_line() != old_cursor_line:
            self.view.scroll_to_mark(buf.get_insert(), 0.1, True, 0.0, 0.3)

    def apply_line_op(self, op: str, arg: str = "") -> bool:
        """执行行操作；返回 False 表示无需改动（顶行上移、末行合并、内容未变等）。

        先展开全部折叠（折叠内容在缓冲区里是物理移除的，选区看不到它），
        再由 lineops 纯函数算出新行列表，整篇替换写回。末尾换行只是行终止符，
        不作为额外空行参与排序/去重/移动，写回时按原样补回。
        """
        if op not in lineops.LINE_OPS:
            raise ValueError(f"unknown line op: {op}")
        self._folding.unfold_all()
        buf = self.buffer
        raw = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        trailing_nl = raw.endswith("\n")
        lines = (raw[:-1] if trailing_nl else raw).split("\n")
        insert = buf.get_iter_at_mark(buf.get_insert())
        span = self._line_span(op, len(lines))
        offset = insert.get_line_offset()
        if op == "split":
            # 分割此行以光标实际所在行与列偏移为准，而非选区覆盖的行范围
            span = (insert.get_line(), insert.get_line())
        result = lineops.transform(op, lines, span, arg=arg, offset=offset)
        if result is None:
            return False
        new_lines, cursor_line = result
        if new_lines == lines:
            return False
        self._replace_lines(new_lines, cursor_line, trailing_nl=trailing_nl)
        return True

    # ------------------------------------------------------------------ 注释
    def comment_delimiters(self) -> tuple[str | None, str | None, str | None]:
        """注释定界符：优先 GtkSource.Language 元数据，缺失时回退静态映射。"""
        lang = self.buffer.get_language()
        if lang is not None:
            line = lang.get_metadata("line-comment-start") or None
            bstart = lang.get_metadata("block-comment-start") or None
            bend = lang.get_metadata("block-comment-end") or None
            if line or (bstart and bend):
                return line, bstart, bend
        lang_id = self._lang_id or formats.lang_for_format(self.format)
        return code_comment.delimiters_for_lang(lang_id)

    def apply_comment_toggle(self) -> bool:
        """对选区覆盖的整行（无选区时当前行）加 / 去代码注释。"""
        delims = self.comment_delimiters()
        if not any(delims):
            self.emit("request-toast", "当前格式无注释定界符")
            return False
        self._folding.unfold_all()
        buf = self.buffer
        raw = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        trailing_nl = raw.endswith("\n")
        lines = (raw[:-1] if trailing_nl else raw).split("\n")
        span = self._selection_lines()
        had_multiline = span is not None and span[1] > span[0]
        if span is None:
            insert = buf.get_iter_at_mark(buf.get_insert())
            span = (insert.get_line(), insert.get_line())
        new_lines, cursor_line = code_comment.toggle_comment(lines, span[0], span[1], delims)
        if new_lines == lines:
            return False
        self._replace_lines(new_lines, cursor_line, trailing_nl=trailing_nl)
        if had_multiline:
            # 注释 / 取消注释不改变行数：恢复整行选区，便于连续切换
            buf = self.buffer
            n = buf.get_line_count()
            s = min(span[0], n - 1)
            e = min(span[1], n - 1)
            start = buf.get_iter_at_line(s)[1]
            end = buf.get_iter_at_line(e + 1)[1] if e + 1 < n else buf.get_end_iter()
            buf.select_range(start, end)
        return True

    def goto_line(self, line: int, *, select_line: bool = False) -> None:
        """把光标移到 0 基行 line 并滚动到视口；select_line 时选中整行（批注跳转用）。"""
        buf = self.buffer
        n = buf.get_line_count()
        line = max(0, min(line, n - 1))
        self.view.grab_focus()
        start = buf.get_iter_at_line(line)[1]  # GTK 4.22 经 Python 暴露为 (ok, iter)
        if select_line:
            if line + 1 < n:
                end = buf.get_iter_at_line(line + 1)[1]
                end.backward_char()
            else:
                end = buf.get_end_iter()
            buf.select_range(start, end)
        else:
            buf.place_cursor(start)
        self.view.scroll_to_mark(buf.get_insert(), 0.1, True, 0.0, 0.3)

    def _insert_template(self, template: str, title: str | None = None) -> None:
        rendered = snippets.render(
            template, title=self.title if title is None else title
        )
        text, cursor = rendered.text, rendered.cursor
        buf = self.buffer
        # 用字符偏移记录插入点：GTK 的 iter 在缓冲区改动后一律失效，
        # 复制出来的 iter 也会失效（曾导致光标落到 0、并打 “Invalid text buffer iterator”）
        start_offset = buf.get_iter_at_mark(buf.get_insert()).get_offset()
        buf.insert_at_cursor(text)
        target = buf.get_iter_at_offset(start_offset + cursor)
        buf.place_cursor(target)
        self.view.scroll_to_mark(buf.get_insert(), 0.1, True, 0.0, 0.3)

    def _on_trigger_key(self, _ctrl, keyval, _code, state) -> bool:
        """Tab 触发词展开。未命中一律返回 False，保留 GtkSource 默认缩进。"""
        if keyval != Gdk.KEY_Tab:
            return False
        if state & Gtk.accelerator_get_default_mod_mask():
            return False
        if self.buffer.get_has_selection():
            return False
        lang = self.trigger_language()
        if not lang:
            return False
        insert = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        line_start = insert.copy()
        line_start.set_line_offset(0)
        before = self.buffer.get_text(line_start, insert, False)
        match = snippets.match_trigger(before[-32:], lang)
        if match is None:
            return False
        start = insert.copy()
        start.backward_chars(match.length)
        self.buffer.begin_user_action()
        try:
            self.buffer.delete(start, insert)
            self._insert_template(match.template)
        finally:
            self.buffer.end_user_action()
        return True

    # ------------------------------------------------------------------ Markdown 格式化工具栏

    # 工具条按钮（图标名, 动作 kind），严格按用户指定顺序；只用图标不要文字，
    # 中文说明置于 tooltip（MD_LABELS）。undo/redo 为窗口级动作，其余走
    # EditorPage.md_format。包裹类可自动识别已包裹选区（去壳/邻接标记去壳），
    # 行前缀类逐行切换。图标由 mdicons 注册，随明暗主题自动重着色。
    MD_BUTTONS: tuple[tuple[str, str], ...] = (
        ("edit-undo-symbolic", "undo"),
        ("edit-redo-symbolic", "redo"),
        ("ink-md-h1-symbolic", "h1"),
        ("ink-md-h2-symbolic", "h2"),
        ("ink-md-h3-symbolic", "h3"),
        ("ink-md-h4-symbolic", "h4"),
        ("ink-md-h5-symbolic", "h5"),
        ("ink-md-h6-symbolic", "h6"),
        ("ink-md-bold-symbolic", "bold"),
        ("ink-md-italic-symbolic", "italic"),
        ("ink-md-highlight-symbolic", "highlight"),
        ("ink-md-strike-symbolic", "strike"),
        ("ink-md-quote-symbolic", "quote"),
        ("ink-md-code-block-symbolic", "code-block"),
        ("ink-md-hr-symbolic", "hr"),
        ("ink-md-bullet-symbolic", "bullet"),
        ("ink-md-number-symbolic", "number"),
        ("ink-md-todo-symbolic", "todo"),
        ("ink-md-todo-done-symbolic", "todo-done"),
        ("ink-md-link-symbolic", "link"),
        ("ink-md-image-symbolic", "image"),
        ("ink-md-table-symbolic", "table"),
        ("ink-md-inline-code-symbolic", "inline-code"),
        ("ink-md-sup-symbolic", "sup"),
        ("ink-md-sub-symbolic", "sub"),
        ("ink-md-underline-symbolic", "underline"),
        ("ink-md-mermaid-symbolic", "mermaid"),
        ("ink-md-math-symbolic", "math"),
        ("ink-md-callout-symbolic", "callout"),
    )
    # 视觉分组（顺序与 MD_BUTTONS 一致，仅插入细竖分隔线）
    MD_GROUPS: tuple[tuple[str, ...], ...] = (
        ("undo", "redo"),
        ("h1", "h2", "h3", "h4", "h5", "h6"),
        ("bold", "italic", "highlight", "strike"),
        ("quote", "code-block", "hr"),
        ("bullet", "number", "todo", "todo-done"),
        ("link", "image", "table"),
        ("inline-code", "sup", "sub", "underline"),
        ("mermaid", "math", "callout"),
    )
    MD_LABELS: dict[str, str] = {
        "undo": "撤销（Ctrl+Z）",
        "redo": "重做（Ctrl+Shift+Z）",
        "h1": "一级标题 #",
        "h2": "二级标题 ##",
        "h3": "三级标题 ###",
        "h4": "四级标题 ####",
        "h5": "五级标题 #####",
        "h6": "六级标题 ######",
        "bold": "加粗 **…**",
        "italic": "斜体 *…*",
        "highlight": "高亮 ==…==",
        "strike": "删除线 ~~…~~",
        "quote": "引用块（> 前缀切换）",
        "code-block": "围栏代码块",
        "hr": "分割线 ---",
        "bullet": "无序列表（- 前缀切换）",
        "number": "有序列表（1. 前缀切换）",
        "todo": "任务列表：待办 - [ ]",
        "todo-done": "任务列表：已完成 - [x]",
        "link": "链接 [文字](url)",
        "image": "图片 ![alt](url)",
        "table": "GFM 表格",
        "inline-code": "行内代码 `…`",
        "sup": "上标 <sup>…</sup>",
        "sub": "下标 <sub>…</sub>",
        "underline": "下划线 <u>…</u>",
        "mermaid": "Mermaid 图 ```mermaid",
        "math": "公式 $$…$$",
        "callout": "提示块 > [!NOTE]",
    }

    # ---- 格式化动作（win.md-format 参数来源，命令面板与工具条共用）

    _MD_WRAP_PAIRS = {
        "bold": ("**", "**"),
        "italic": ("*", "*"),
        "strike": ("~~", "~~"),
        "highlight": ("==", "=="),
        "inline-code": ("`", "`"),
        "sup": ("<sup>", "</sup>"),
        "sub": ("<sub>", "</sub>"),
        "underline": ("<u>", "</u>"),
    }
    def md_format(self, kind: str) -> None:
        """统一入口：包裹类 / 行前缀类 / 特殊插入。无编辑效果时静默返回。"""
        if kind in self._MD_WRAP_PAIRS:
            self._md_wrap_pair(*self._MD_WRAP_PAIRS[kind])
        elif kind in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._md_heading(int(kind[1]))
        elif kind == "todo":
            self._md_task(done=False)
        elif kind == "todo-done":
            self._md_task(done=True)
        elif kind in ("bullet", "number", "quote"):
            self._md_line_prefix(kind)
        elif kind == "link":
            self._md_link(image=False)
        elif kind == "image":
            self._md_link(image=True)
        elif kind == "code-block":
            self._md_code_block()
        elif kind == "hr":
            self._md_insert_block("---\n", cursor=4)
        elif kind == "table":
            self._md_insert_block(
                "| 列 1 | 列 2 | 列 3 |\n| --- | --- | --- |\n|  |  |  |\n",
                select=(2, 4),
            )
        elif kind == "mermaid":
            self._md_fence("mermaid", "graph TD\n    A --> B")
        elif kind == "math":
            self._md_math()
        elif kind == "callout":
            self._md_callout()

    def _select_offsets(self, start: int, end: int) -> None:
        """按字符偏移设置选区（光标定位用，越界自动钳制）。"""
        n = self.buffer.get_char_count()
        start = max(0, min(int(start), n))
        end = max(start, min(int(end), n))
        self.buffer.select_range(
            self.buffer.get_iter_at_offset(start), self.buffer.get_iter_at_offset(end)
        )

    def _md_sel_offsets(self) -> tuple[int, int]:
        """选区字符偏移 (start, end)。注意 get_selection_bounds() 返回的
        二元组是 head/anchor 顺序（不保证 start 在前），且 TextIter 之间
        的 sorted() 比较不可靠（探针实证 [7,2] 视为已序），必须按数值排。"""
        sel = self.buffer.get_selection_bounds()
        if sel and len(sel) == 2:
            a, b = sel[0].get_offset(), sel[1].get_offset()
            return (a, b) if a <= b else (b, a)
        off = self.buffer.get_iter_at_mark(self.buffer.get_insert()).get_offset()
        return off, off

    def _md_wrap_pair(self, left: str, right: str) -> None:
        """包裹选区 / 去壳 / 邻接标记去壳 / 无选区时插入标记对。

        与 Android editor.js 的 bn() 同语义：选中文本已含首尾标记 → 去壳；
        选区两侧紧邻同款标记 → 去掉邻接标记；否则插入标记对并保持文本选中。
        left/right 可不同（HTML 标签如 <sup> / </sup>）。
        """
        b = self.buffer
        L, R = len(left), len(right)
        so, eo = self._md_sel_offsets()
        text = b.get_text(b.get_iter_at_offset(so), b.get_iter_at_offset(eo), False)
        if text and len(text) >= L + R and text.startswith(left) and text.endswith(right):
            inner = text[L : len(text) - R]
            b.begin_user_action()
            b.delete(b.get_iter_at_offset(so), b.get_iter_at_offset(eo))
            b.insert(b.get_iter_at_offset(so), inner)
            self._select_offsets(so, so + len(inner))
            b.end_user_action()
            return
        if (
            so >= L
            and b.get_text(b.get_iter_at_offset(so - L), b.get_iter_at_offset(so), False) == left
            and b.get_text(b.get_iter_at_offset(eo), b.get_iter_at_offset(eo + R), False) == right
        ):
            b.begin_user_action()
            b.delete(b.get_iter_at_offset(eo), b.get_iter_at_offset(eo + R))
            b.delete(b.get_iter_at_offset(so - L), b.get_iter_at_offset(so))
            self._select_offsets(so - L, eo - L)
            b.end_user_action()
            return
        b.begin_user_action()
        b.insert(b.get_iter_at_offset(eo), right)
        b.insert(b.get_iter_at_offset(so), left)
        self._select_offsets(so + L, eo + L)
        b.end_user_action()

    _MD_PREFIX_RES = {
        "h1": re.compile(r"^#{1,6}\s*"),
        "bullet": re.compile(r"^[-*]\s+"),
        "number": re.compile(r"^\d+\.\s+"),
        "todo": re.compile(r"^[-*]\s\[[ xX]\]\s*"),
        "quote": re.compile(r"^>\s?"),
    }

    def _iter_line_offsets(self) -> list[tuple[int, int]]:
        """选区覆盖的整行（起止行号），返回各行的 (起始偏移, 行文本)。"""
        b = self.buffer
        so, eo = self._md_sel_offsets()
        line_a = b.get_iter_at_offset(so).get_line()
        line_b = b.get_iter_at_offset(eo).get_line()
        out: list[tuple[int, int]] = []
        for ln in range(line_a, line_b + 1):
            _ok, it = b.get_iter_at_line(ln)  # GTK 4.22 经 Python 暴露为 (ok, iter) 元组
            start = it.get_offset()
            end = it.copy()
            end.forward_to_line_end()
            out.append((start, b.get_text(it, end, False)))
        return out

    def _md_heading(self, level: int) -> None:
        """标题前缀切换：同级 → 去掉；异级 → 换级；无 → 加。

        偏移位移注意：编辑会改变后续行偏移，因此按行号**倒序**应用
        （start_off 大的先编辑），前面行的偏移保持有效。
        """
        b = self.buffer
        lines = self._iter_line_offsets()
        pat = self._MD_PREFIX_RES["h1"]
        edits: list[tuple[int, int, str]] = []  # (start, delete_len, insert)
        for start_off, text in lines:
            m = pat.match(text)
            if m and len(m.group(0).rstrip()) == level:
                edits.append((start_off, len(m.group(0)), ""))
            elif m:
                edits.append((start_off, len(m.group(0)), "#" * level + " "))
            else:
                edits.append((start_off, 0, "#" * level + " "))
        self._apply_line_edits(edits)

    def _md_line_prefix(self, kind: str) -> None:
        """行前缀类切换：本类前缀全覆盖 → 移除；否则给缺失行加上。

        有序列表按行内出现顺序重新编号（与 Android El() 同语义）。
        编辑按倒序应用（同 _md_heading，防止偏移位移）。
        """
        b = self.buffer
        lines = self._iter_line_offsets()
        pat = self._MD_PREFIX_RES[kind]

        def has(text: str) -> bool:
            return bool(pat.match(text.lstrip()) or pat.match(text))

        all_have = all(has(t) for _, t in lines)
        # 先按原始顺序算好每行的 (start, delete_len, insert)
        edits: list[tuple[int, int, str]] = []
        num = 1
        for start_off, text in lines:
            m = pat.match(text)
            if m:
                if all_have:
                    edits.append((start_off, len(m.group(0)), ""))
                else:
                    edits.append((start_off, 0, ""))  # 已有前缀的行不动
                    num += 1 if kind == "number" else 0
                continue
            if kind == "bullet":
                ins = "- "
            elif kind == "number":
                ins = f"{num}. "
                num += 1
            elif kind == "todo":
                ins = "- [ ] "
            else:
                ins = "> "
            edits.append((start_off, 0, ins))
        self._apply_line_edits(edits)

    def _md_task(self, done: bool) -> None:
        """任务列表前缀切换：- [ ] 待办 / - [x] 已完成。

        所有行都已是目标态 → 移除前缀；否则把已有任务态换成目标态、
        缺失行补上目标态。这样「待办」与「已完成」两个按钮可互相切换。
        """
        pat = self._MD_PREFIX_RES["todo"]
        target = "- [x] " if done else "- [ ] "
        edits: list[tuple[int, int, str]] = []
        for start_off, text in self._iter_line_offsets():
            m = pat.match(text)
            if m:
                cur_done = m.group(0)[3:4].lower() == "x"
                edits.append((start_off, len(m.group(0)), "" if cur_done == done else target))
            else:
                edits.append((start_off, 0, target))
        self._apply_line_edits(edits)

    def _apply_line_edits(self, edits: list[tuple[int, int, str]]) -> None:
        """倒序应用行编辑（start_off 降序），并给整组编辑合并为一次撤销。"""
        if not any(d or ins for _, d, ins in edits):
            return
        b = self.buffer
        b.begin_user_action()
        cursor = -1
        for start_off, del_len, insert in sorted(edits, key=lambda e: -e[0]):
            if del_len:
                b.delete(
                    b.get_iter_at_offset(start_off),
                    b.get_iter_at_offset(start_off + del_len),
                )
            if insert:
                b.insert(b.get_iter_at_offset(start_off), insert)
            cursor = start_off + len(insert)
        b.end_user_action()
        if cursor >= 0:
            self._select_offsets(cursor, cursor)

    def _md_link(self, image: bool = False) -> None:
        """链接 [文字](url) 或图片 ![alt](url)。

        有选区时把选中文本作为显示文字/alt 并选中 url 占位；无选区时
        插入 [文字](url) / ![alt](url) 并选中文字/alt 占位。
        """
        b = self.buffer
        so, eo = self._md_sel_offsets()
        text = b.get_text(b.get_iter_at_offset(so), b.get_iter_at_offset(eo), False)
        bang = "!" if image else ""
        b.begin_user_action()
        if text:
            insert = f"{bang}[{text}](url)"
            b.delete(b.get_iter_at_offset(so), b.get_iter_at_offset(eo))
            b.insert(b.get_iter_at_offset(so), insert)
            head = so + len(insert) - len("url)")
            self._select_offsets(head, head + len("url"))
        else:
            placeholder = "alt" if image else "文字"
            insert = f"{bang}[{placeholder}](url)"
            b.insert(b.get_iter_at_offset(so), insert)
            start = so + len(bang) + 1
            self._select_offsets(start, start + len(placeholder))
        b.end_user_action()

    def _md_insert_block(
        self, insert: str, *, cursor: int = 0, select: tuple[int, int] | None = None
    ) -> None:
        """插入独占一行的块；当前行已有文本时先补换行，再定位光标/选中占位。"""
        b = self.buffer
        so, eo = self._md_sel_offsets()
        b.begin_user_action()
        b.delete(b.get_iter_at_offset(so), b.get_iter_at_offset(eo))
        it = b.get_iter_at_offset(so)
        ls = it.copy()
        ls.set_line_index(0)
        le = it.copy()
        le.forward_to_line_end()
        prefix = "\n" if b.get_text(ls, le, False).strip() else ""
        b.insert(b.get_iter_at_offset(so), prefix + insert)
        base = so + len(prefix)
        if select is not None:
            self._select_offsets(base + select[0], base + select[1])
        else:
            pos = base + cursor
            self._select_offsets(pos, pos)
        b.end_user_action()

    def _md_fence(self, lang: str, sample: str) -> None:
        """插入围栏块（如 ```mermaid）；有选区则包住选区，否则给出可渲染示例。"""
        b = self.buffer
        so, eo = self._md_sel_offsets()
        text = b.get_text(b.get_iter_at_offset(so), b.get_iter_at_offset(eo), False)
        head = f"```{lang}\n"
        body = text if text else sample
        insert = f"{head}{body}\n```\n"
        sel = (len(head), len(head) + len(text)) if text else None
        self._md_insert_block(insert, cursor=len(head), select=sel)

    def _md_math(self) -> None:
        """插入块级公式 $$…$$；有选区则包住选区。"""
        b = self.buffer
        so, eo = self._md_sel_offsets()
        text = b.get_text(b.get_iter_at_offset(so), b.get_iter_at_offset(eo), False)
        if text:
            self._md_insert_block(f"$$\n{text}\n$$\n", select=(3, 3 + len(text)))
        else:
            self._md_insert_block("$$\n\n$$\n", cursor=3)

    def _md_callout(self) -> None:
        """插入 GitHub 风格提示块 > [!NOTE]；选中 NOTE 便于改类型。"""
        b = self.buffer
        so, eo = self._md_sel_offsets()
        text = b.get_text(b.get_iter_at_offset(so), b.get_iter_at_offset(eo), False)
        if text:
            body = "\n".join(
                ln if ln.startswith(">") else ("> " + ln)
                for ln in text.split("\n")
            )
            self._md_insert_block(f"> [!NOTE]\n{body}\n", select=(4, 8))
        else:
            self._md_insert_block("> [!NOTE]\n> ", select=(4, 8))

    def _md_code_block(self) -> None:
        b = self.buffer
        so, eo = self._md_sel_offsets()
        text = b.get_text(b.get_iter_at_offset(so), b.get_iter_at_offset(eo), False)
        b.begin_user_action()
        if text:
            inner = text if text.endswith("\n") else text
            insert = f"```\n{inner}\n```"
        else:
            insert = "```\n\n```"
        b.delete(b.get_iter_at_offset(so), b.get_iter_at_offset(eo))
        b.insert(b.get_iter_at_offset(so), insert)
        if text:
            self._select_offsets(so + 4, so + 4 + len(inner))
        else:
            self._select_offsets(so + 4, so + 4)
        b.end_user_action()

    # ------------------------------------------------------------------ 图片拖放

    @staticmethod
    def _build_context_menu() -> Gio.Menu:
        """编辑区右键追加菜单（menu model 引用既有 win.* 动作，无需新动作）。

        行操作子菜单覆盖光标/选区锚定的行级编辑；批量类（去重 / 删空行 /
        排序）无选区时作用于全文，顶行上移、末行合并等无意义操作自身有
        toast 提示，不会静默改动。
        """
        ops = Gio.Menu()
        for label, action in (
            ("重复此行", "win.line-duplicate"),
            ("删除此行", "win.line-delete"),
            ("上移此行", "win.line-move-up"),
            ("下移此行", "win.line-move-down"),
            ("分割此行", "win.line-split"),
            ("合并选取行", "win.line-join"),
            ("上方插入空行", "win.line-insert-above"),
            ("下方插入空行", "win.line-insert-below"),
            ("删除重复行", "win.line-dedup"),
            ("删除空行", "win.line-blank"),
            ("增加行号", "win.line-add-line-numbers"),
            ("删除行首尾空格", "win.line-strip-lines"),
        ):
            ops.append(label, action)
        sort = Gio.Menu()
        for mode, label in lineops.SORT_LABELS.items():
            sort.append(label, f"win.line-sort('{mode}')")
        ops.append_submenu("行排序", sort)
        enc = Gio.Menu()
        for label, token in doc_encoding.ENCODING_CHOICES:
            enc.append(label, f"win.doc-encoding('{token}')")
        # 换行符平铺（1.18.49）：不再套二级「换行符」子菜单，与编码项同级列出
        for label, token in doc_encoding.LINE_ENDING_CHOICES:
            enc.append(label, f"win.doc-line-ending('{token}')")
        menu = Gio.Menu()
        menu.append_submenu("编码与换行", enc)
        menu.append_submenu("行操作", ops)
        menu.append("注释 / 取消注释", "win.comment-toggle")
        menu.append("添加批注…", "win.annotation-add")
        menu.append("查看批注…", "win.annotations")
        menu.append("历史版本", "win.versions")
        menu.append("格式化排版", "win.format-doc")
        menu.append("管道外部命令…", "win.pipe")
        menu.append("简体 → 繁体", "win.convert-s2t")
        menu.append("繁体 → 简体", "win.convert-t2s")
        return menu

    def _make_drop_controller(self) -> Gtk.DropTarget:
        target = Gtk.DropTarget()
        target.set_gtypes([Gdk.FileList])
        target.set_actions(Gdk.DragAction.COPY)
        target.connect("drop", self._on_drop)
        return target

    def _on_drop(self, _target, value, _x, _y) -> bool:
        files = value.get_files()
        paths = [f.get_path() for f in files if f.get_path()]
        if not paths:
            return False
        window = self.get_root()
        if window is not None and hasattr(window, "handle_dropped_files"):
            window.handle_dropped_files(paths)
            return True
        return False

    # ------------------------------------------------------------------ 统计

    def cursor_line_col(self) -> tuple[int, int]:
        """光标位置（1 基行列）：状态栏 Ln,Col 用。"""
        it = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        return it.get_line() + 1, it.get_line_offset() + 1

    def stats(self) -> tuple[int, int]:
        return count_stats(self.snapshot_text())

    def selection_stats(self) -> tuple[int, int] | None:
        """选区字符/词统计（1.18.48）：无选区返回 None，状态栏沿用全文缓存。

        选区文本取 buffer 原始可见内容（折叠物理移除的部分不在选区内）。
        """
        start, end = self._md_sel_offsets()
        if start >= end:
            return None
        buf = self.buffer
        text = buf.get_text(
            buf.get_iter_at_offset(start), buf.get_iter_at_offset(end), True
        )
        return count_stats(text)


def count_stats(text: str) -> tuple[int, int]:
    """字符数与中英混排词数（CJK 按字计、其余按空白分词）。"""
    cjk = 0
    latin_chars: list[str] = []
    for ch in text:
        code = ord(ch)
        if 0x3040 <= code <= 0x30FF or 0x3400 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF:
            cjk += 1
            latin_chars.append(" ")
        else:
            latin_chars.append(ch)
    words = len("".join(latin_chars).split())
    return len(text), words
