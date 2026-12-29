"""Goto Anything 弹框（1.18.44）：笔记库 + 可选项目目录的模糊快速跳转。

- 输入即过滤（fuzzy_score 纯内存排名），↑/↓ 选择、Enter 打开、Esc 关闭；
- 底部「项目目录…」按钮选择/更换目录，由宿主窗口持久化；
- 不手动加关闭按钮：Adw.Dialog 自带 CSD（避免双 X）。
"""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import goto  # noqa: E402


class GotoDialog(Adw.Dialog):
    def __init__(self, *, docs, project_dir: str | None,
                 on_doc, on_file, on_project_dir_chosen) -> None:
        super().__init__()
        self._on_doc = on_doc
        self._on_file = on_file
        self._on_project_dir = on_project_dir_chosen
        self._project_dir = Path(project_dir) if project_dir else None
        self._docs = list(docs)
        self._displayed: list[goto.GotoItem] = []
        self._cursor = 0
        self._dir_dialog = None

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self._title = Adw.WindowTitle(
            title="跳转到…",
            subtitle=self._subtitle(),
        )
        header.set_title_widget(self._title)
        toolbar.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                       margin_start=12, margin_end=12, margin_top=10, margin_bottom=10)
        self.entry = Gtk.Entry(
            placeholder_text="输入文件名或笔记标题（支持模糊匹配，如 md main）",
            activates_default=False,
            hexpand=True,
        )
        self.entry.connect("changed", self._on_changed)
        body.append(self.entry)

        self.listbox = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.connect("row-activated", self._on_row_activated)
        scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True, min_content_height=280)
        scroller.set_child(self.listbox)
        body.append(scroller)

        dir_btn = Gtk.Button(label="设置项目目录…", css_classes=["flat"], halign=Gtk.Align.START)
        dir_btn.connect("clicked", self._pick_project_dir)
        body.append(dir_btn)

        toolbar.set_content(body)
        self.set_child(toolbar)
        self.set_content_width(640)
        self.set_content_height(440)

        ec = Gtk.EventControllerKey.new()
        ec.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.entry.add_controller(ec)
        ec.connect("key-pressed", self._on_key_pressed)

        self._rebuild_items()
        self.entry.grab_focus()

    def _subtitle(self) -> str:
        if self._project_dir is not None:
            return f"笔记库 + 项目目录：{self._project_dir}"
        return "笔记库（可在下方设置项目目录）"

    def _rebuild_items(self) -> None:
        self._items = goto.collect_doc_items(self._docs)
        if self._project_dir is not None and self._project_dir.is_dir():
            self._items += goto.collect_dir_items(self._project_dir)
        self._title.set_subtitle(self._subtitle())
        self._on_changed()

    def set_documents(self, docs) -> None:
        self._docs = list(docs)
        self._rebuild_items()

    def set_project_dir(self, path: str | Path | None) -> None:
        self._project_dir = Path(path) if path else None
        self._rebuild_items()

    def _on_changed(self, *_args) -> None:
        self._displayed = goto.rank_items(self.entry.get_text(), self._items)
        self._cursor = min(self._cursor, max(0, len(self._displayed) - 1))
        child = self.listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.listbox.remove(child)
            child = nxt
        for item in self._displayed:
            self.listbox.append(self._build_row(item))
        if self._displayed:
            row = self.listbox.get_row_at_index(self._cursor)
            if row is not None:
                self.listbox.select_row(row)

    @staticmethod
    def _build_row(item: goto.GotoItem) -> Gtk.ListBoxRow:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10,
                      margin_start=8, margin_end=8, margin_top=3, margin_bottom=3)
        kind = Gtk.Label(label="笔记" if item.kind == "doc" else "文件",
                         css_classes=["dim-label", "caption"])
        kind.set_size_request(34, -1)
        box.append(kind)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
        lbl = Gtk.Label(label=item.label, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        detail = Gtk.Label(label=item.detail, xalign=0,
                           css_classes=["dim-label", "caption"],
                           ellipsize=Pango.EllipsizeMode.END)
        col.append(lbl)
        col.append(detail)
        box.append(col)
        row = Gtk.ListBoxRow()
        row.set_child(box)
        return row

    def _activate(self, item: goto.GotoItem | None) -> None:
        if item is None:
            return
        if item.kind == "doc":
            self._on_doc(item.target)
        else:
            self._on_file(item.target)
        self.close()

    def _on_row_activated(self, _listbox, row) -> None:
        idx = row.get_index()
        if 0 <= idx < len(self._displayed):
            self._activate(self._displayed[idx])

    def _on_key_pressed(self, _ctrl, keyval, _keycode, state) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        n = len(self._displayed)
        if keyval == Gdk.KEY_Down and n > 0:
            self._cursor = (self._cursor + 1) % n
        elif keyval == Gdk.KEY_Up and n > 0:
            self._cursor = (self._cursor - 1) % n
        elif keyval == Gdk.KEY_Return:
            self._activate(self._displayed[self._cursor] if n else None)
            return True
        else:
            return False
        row = self.listbox.get_row_at_index(self._cursor)
        if row is not None:
            self.listbox.select_row(row)
            row.grab_focus()
            self.entry.grab_focus()
        return True

    def _pick_project_dir(self, *_args) -> None:
        dialog = Gtk.FileDialog(title="选择项目目录", modal=True)
        if self._project_dir is not None and self._project_dir.is_dir():
            dialog.set_initial_folder(Gio.File.new_for_path(str(self._project_dir)))
        dialog.select_folder(self, None, self._on_dir_chosen, None)

    def _on_dir_chosen(self, dialog, result, _data) -> None:
        try:
            gfile = dialog.select_folder_finish(result)
        except GLib.Error:
            return
        path = gfile.get_path() if gfile is not None else None
        if path:
            self.set_project_dir(path)
            self._on_project_dir(path)
