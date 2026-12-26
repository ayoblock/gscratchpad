"""独立窗口文档对比（1.18.34）。

按用户拍板 Q2 = 1A + C / 来源「全部笔记与磁盘各选一个」/ 只读：
- 左侧从笔记库（store.all_documents()）选一篇，右侧从磁盘选一个文本文件；
- 逐行差异高亮（delete 红 / insert 绿 / empty 灰占位），两侧行按 opcode
  对齐补空行、行数恒等，故滚动按视口比例双向联动；
- 两侧均只读（不可编辑、不显示光标）；不触碰 Store 内容，不参与单实例
  主窗口的 session 恢复。
"""

from __future__ import annotations

import os
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from .compare_diff import DiffResult, DiffRow, build_diff, read_document_text  # noqa: E402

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
        self._link_source: str | None = None
        self._dark = Adw.StyleManager.get_default().get_dark()

        header = Adw.HeaderBar()
        self._title = Adw.WindowTitle(title="文档对比", subtitle="选择笔记与磁盘文件")
        header.set_title_widget(self._title)
        close_btn = Gtk.Button(
            icon_name="window-close-symbolic", tooltip_text="关闭对比窗口"
        )
        close_btn.connect("clicked", lambda *_: self.close())
        header.pack_end(close_btn)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.append(header)
        root.append(self._build_selectors())
        root.append(self._build_diff_area())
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
        self.left_adj.connect("value-changed", self._on_left_scrolled)
        self.right_adj.connect("value-changed", self._on_right_scrolled)
        area.append(self.left_scroller)
        area.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        area.append(self.right_scroller)
        self._apply_tags()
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
        self._render(self.left_view.get_buffer(), self._result.left)
        self._render(self.right_view.get_buffer(), self._result.right)
        self._title.set_subtitle(self._result.summary)
        self._status.set_label(
            f"{left_name}  ↔  {right_name} · 只读 · 两侧滚动联动 · {self._result.summary}"
        )
        # 内容重算后归位顶部，避免旧滚动位置残留
        self._set_scroll(self.left_adj, 0.0)
        self._set_scroll(self.right_adj, 0.0)

    @staticmethod
    def _render(buf: Gtk.TextBuffer, rows: list[DiffRow]) -> None:
        buf.set_text("")
        it = buf.get_start_iter()
        for row in rows:
            no = f"{row.line_no:>5}" if row.line_no is not None else "     "
            line = f"{no} │ {row.text}\n"
            if row.kind in ("delete", "insert", "empty"):
                buf.insert_with_tags_by_name(it, line, row.kind)
            else:
                buf.insert(it, line)

    # ------------------------------------------------------------------ 滚动联动

    @staticmethod
    def _set_scroll(adj: Gtk.Adjustment, value: float) -> None:
        span = max(0.0, adj.get_upper() - adj.get_page_size())
        adj.set_value(min(span, max(0.0, value)))

    def _link(self, src: Gtk.Adjustment, dst: Gtk.Adjustment, who: str) -> None:
        """按比例同步另一侧；链接期间抑制回声，避免来回拉扯。"""
        if self._link_source is not None and self._link_source != who:
            return
        span_s = src.get_upper() - src.get_page_size()
        span_d = dst.get_upper() - dst.get_page_size()
        frac = src.get_value() / span_s if span_s > 0 else 0.0
        self._link_source = who
        try:
            self._set_scroll(dst, frac * span_d)
        finally:
            self._link_source = None

    def _on_left_scrolled(self, *_args) -> None:
        self._link(self.left_adj, self.right_adj, "left")

    def _on_right_scrolled(self, *_args) -> None:
        self._link(self.right_adj, self.left_adj, "right")

    def _on_close_request(self, *_args) -> bool:
        if self._path_timer is not None:
            GLib.source_remove(self._path_timer)
            self._path_timer = None
        return False
