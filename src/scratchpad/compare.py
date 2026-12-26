"""独立窗口文档对比（1.18.34）。

按用户拍板 Q2 = 1A + C / 来源「全部笔记与磁盘各选一个」/ 只读：
- 左侧从笔记库（store.all_documents()）选一篇，右侧从磁盘选一个文本文件；
- 逐行差异高亮（delete 红 / insert 绿 / empty 灰占位），两侧行按 opcode
  对齐补空行、行数恒等，故滚动按视口比例双向联动；
- 两侧均只读（不可编辑、不显示光标）；不触碰 Store 内容，不参与单实例
  主窗口的 session 恢复；
- 1.18.43：只看差异（上下 3 行 context）/ 跳转差异（循环回绕）与滚动
  联动均由 diff_nav.DiffNavController 提供（与版本对比窗口共用）。
"""

from __future__ import annotations

import os
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from .compare_diff import DiffResult, build_diff, read_document_text  # noqa: E402
from .diff_nav import DiffNavController  # noqa: E402

# 差异行底色（随明暗主题切换；TextTag 用 RGBA，不解析 CSS 变量）
_COLORS = {
    "light": {
        "delete": (0.96, 0.86, 0.86, 1.0),
        "insert": (0.86, 0.95, 0.86, 1.0),
        "empty": (0.96, 0.96, 0.96, 1.0),
    },
    "dark": {
        "delete": (0.42, 0.22, 0.22, 1.0),
        "insert": (0.20, 0.40, 0.22, 1.0),
        "empty": (0.18, 0.18, 0.18, 1.0),
    },
}


def _rgba(rgba: tuple[float, float, float, float]) -> Gdk.RGBA:
    out = Gdk.RGBA()
    out.parse(f"rgba({int(rgba[0]*255)},{int(rgba[1]*255)},{int(rgba[2]*255)},{rgba[3]})")
    return out


class CompareWindow(Adw.Window):
    """只读、滚动联动的逐行文档对比窗口。"""

    def __init__(self, main_window, store) -> None:
        super().__init__(
            transient_for=main_window,
            title="文档对比",
            default_width=1100,
            default_height=700,
        )
        self._main = main_window
        self.store = store
        self._documents: list = []
        self._result = DiffResult()
        self._path_timer: int | None = None
        self._dark = Adw.StyleManager.get_default().get_dark()

        header = Adw.HeaderBar()
        self._title = Adw.WindowTitle(title="文档对比", subtitle="选择笔记与磁盘文件")
        header.set_title_widget(self._title)
        # 不手动加关闭按钮：Adw.Window 的 CSD 标题栏右侧自带系统关闭按钮，
        # 再 pack_end 一个会出现两个 X（同设置弹框 / 版本对比）。

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.append(header)
        root.append(self._build_selectors())
        root.append(self._build_diff_area())
        header.pack_start(self._nav.controls)
        self._status = Gtk.Label(
            label="只读 · 两侧滚动联动",
            css_classes=["dim-label", "caption"],
            xalign=0,
            margin_start=10,
            margin_end=10,
            margin_top=4,
            margin_bottom=6,
        )
        root.append(self._status)
        self.set_content(root)

        self.connect("close-request", self._on_close_request)
        self._load_documents()

    def _build_selectors(self) -> Gtk.Box:
        bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=10,
            margin_start=10,
            margin_end=10,
            margin_top=8,
            margin_bottom=8,
        )
        # 左：笔记库下拉
        left = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, hexpand=True)
        left.append(Gtk.Label(label="笔记：", xalign=0))
        self._doc_model = Gtk.StringList.new([])
        self._doc_dropdown = Gtk.DropDown.new(self._doc_model, None)
        self._doc_dropdown.set_hexpand(True)
        self._doc_dropdown.connect("notify::selected", self._on_doc_selected)
        left.append(self._doc_dropdown)

        # 右：磁盘文件路径（可直接输入回车，或点「浏览…」）
        right = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, hexpand=True)
        right.append(Gtk.Label(label="磁盘文件：", xalign=0))
        self._path_entry = Gtk.Entry(
            placeholder_text="输入本机文件路径后回车，或点「浏览…」", hexpand=True
        )
        self._path_entry.connect("changed", self._on_path_changed)
        self._path_entry.connect("activate", self._on_path_activate)
        right.append(self._path_entry)
        browse = Gtk.Button(label="浏览…")
        browse.connect("clicked", self._on_browse)
        right.append(browse)

        bar.append(left)
        bar.append(right)
        return bar

    def _build_diff_area(self) -> Gtk.Box:
        area = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, hexpand=True, vexpand=True)
        self.left_view = self._make_view()
        self.right_view = self._make_view()
        self.left_scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        self.left_scroller.set_child(self.left_view)
        self.right_scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        self.right_scroller.set_child(self.right_view)
        self.left_adj = self.left_scroller.get_vadjustment()
        self.right_adj = self.right_scroller.get_vadjustment()
        area.append(self.left_scroller)
        area.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        area.append(self.right_scroller)
        self._apply_tags()
        self._nav = DiffNavController(
            self.left_view, self.right_view, self.left_scroller, self.right_scroller
        )
        self._install_keys()
        return area

    def _make_view(self) -> Gtk.TextView:
        view = Gtk.TextView(
            editable=False,
            cursor_visible=False,
            wrap_mode=Gtk.WrapMode.NONE,
            monospace=True,
            css_classes=["scratchpad-editor"],
            left_margin=6,
            right_margin=6,
            top_margin=4,
            bottom_margin=4,
        )
        return view

    def _apply_tags(self) -> None:
        palette = _COLORS["dark" if self._dark else "light"]
        for view in (self.left_view, self.right_view):
            buf = view.get_buffer()
            table = buf.get_tag_table()
            for kind, rgba in palette.items():
                if table.lookup(kind) is None:
                    buf.create_tag(kind, background_rgba=_rgba(rgba))

    # ------------------------------------------------------------------ 数据来源

    def _load_documents(self) -> None:
        self._documents = sorted(
            self.store.all_documents(), key=lambda d: (d.title or "").lower()
        )
        labels = [
            f"{d.title or '未命名'} ({d.format.upper()})" for d in self._documents
        ]
        self._doc_model = Gtk.StringList.new(labels)
        self._doc_dropdown.set_model(self._doc_model)
        self._recompute()

    def _selected_document(self):
        idx = self._doc_dropdown.get_selected()
        if 0 <= idx < len(self._documents):
            return self._documents[idx]
        return None

    def _on_doc_selected(self, *_args) -> None:
        self._recompute()

    def _on_path_changed(self, *_args) -> None:
        if self._path_timer is not None:
            GLib.source_remove(self._path_timer)
        self._path_timer = GLib.timeout_add(350, self._on_path_debounced)

    def _on_path_debounced(self) -> bool:
        self._path_timer = None
        self._recompute()
        return False

    def _on_path_activate(self, *_args) -> None:
        if self._path_timer is not None:
            GLib.source_remove(self._path_timer)
            self._path_timer = None
        self._recompute()

    def _on_browse(self, *_args) -> None:
        dialog = Gtk.FileDialog(title="选择对比文件", modal=True)
        dialog.set_filters(self._main._build_open_filters())
        dialog.open(self, None, self._on_file_chosen, None)

    def _on_file_chosen(self, dialog, result, _data) -> None:
        try:
            gfile = dialog.open_finish(result)
        except GLib.Error:
            return
        path = gfile.get_path() if gfile is not None else None
        if path:
            self._path_entry.set_text(path)
            self._recompute()

    # ------------------------------------------------------------------ 差异渲染

    def _recompute(self) -> None:
        doc = self._selected_document()
        left_text = doc.content if doc is not None else ""
        left_name = doc.title or "未命名" if doc is not None else "（无笔记）"

        raw_path = self._path_entry.get_text().strip()
        right_text = ""
        right_name = "（未选择磁盘文件）"
        if raw_path:
            try:
                right_text = read_document_text(Path(raw_path).expanduser())
                right_name = os.path.basename(raw_path)
            except (OSError, ValueError) as exc:
                right_name = f"读取失败：{exc}"

        self._result = build_diff(left_text, right_text)
        self._nav.set_result(self._result)
        self._title.set_subtitle(self._result.summary)
        self._status.set_label(
            f"{left_name}  ↔  {right_name} · 只读 · 两侧滚动联动 · {self._result.summary}"
        )

    def _install_keys(self) -> None:
        """Alt+↑/↓ 跳转差异（窗口级，循环回绕）。"""
        ec = Gtk.EventControllerKey.new()
        self.add_controller(ec)
        ec.connect("key-pressed", self._on_key_pressed)

    def _on_key_pressed(self, _ctrl, keyval, _keycode, state) -> bool:
        if not (state & Gdk.ModifierType.ALT_MASK):
            return False
        if keyval == Gdk.KEY_Down:
            self._nav.jump(1)
            return True
        if keyval == Gdk.KEY_Up:
            self._nav.jump(-1)
            return True
        return False

    # ------------------------------------------------------------------ 滚动联动

    def _on_close_request(self, *_args) -> bool:
        if self._path_timer is not None:
            GLib.source_remove(self._path_timer)
            self._path_timer = None
        return False
