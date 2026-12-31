"""页内批注栏（1.18.52）：并入大纲栏，作为「大纲 / 批注」双页签之一。

- 内嵌输入行为当前光标行添加批注（锚点 = 该行原文片段），不再弹独立 Adw.Dialog；
- 列表逐条显示行号、锚点摘要、备注与时间，支持编辑 / 删除 / 跳转到该行；
- 所有变更通过宿主窗口落地到 Store，本组件不触碰数据库；
- 与 OutlinePanel 共享右侧可拖拽栏，外观沿用 .outline-inline 无缝配色。
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk, Pango  # noqa: E402

from . import annotations as ann_mod  # noqa: E402


class AnnotationsPanel(Gtk.Box):
    def __init__(self, window) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL,
                         css_classes=["outline-inline-content"])
        self.window = window
        self._annotations: list[ann_mod.Annotation] = []
        self._current_line = 0
        self._current_anchor = ""

        bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=6,
            margin_start=12,
            margin_end=6,
            margin_top=6,
            margin_bottom=2,
        )
        bar.append(Gtk.Image(icon_name="annotations-text-symbolic", css_classes=["dim-label"]))
        self.count_label = Gtk.Label(label="批注", xalign=0, hexpand=True,
                                     css_classes=["dim-label"])
        bar.append(self.count_label)
        self.append(bar)

        # ---- 内嵌新增区：当前行 + 锚点摘要 + 输入行 + 添加按钮
        add_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=5,
            margin_start=12,
            margin_end=12,
            margin_top=4,
            margin_bottom=8,
        )
        self.line_label = Gtk.Label(label="为第 1 行添加批注", xalign=0,
                                    css_classes=["caption"])
        add_box.append(self.line_label)
        self.anchor_label = Gtk.Label(
            label="（空行）", xalign=0, css_classes=["dim-label", "caption"],
            ellipsize=Pango.EllipsizeMode.END,
        )
        add_box.append(self.anchor_label)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.entry = Gtk.Entry(placeholder_text="输入审阅备注…", hexpand=True)
        self.entry.connect("activate", self._on_add_clicked)
        add_btn = Gtk.Button(label="添加", css_classes=["suggested-action"])
        add_btn.connect("clicked", self._on_add_clicked)
        row.append(self.entry)
        row.append(add_btn)
        add_box.append(row)
        self.append(add_box)

        self.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        self.listbox = Gtk.ListBox(css_classes=["navigation-sidebar", "outline-list"])
        self.listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(self.listbox)
        self.append(scroller)

        self._render()

    def set_annotations(self, annotations: list[ann_mod.Annotation]) -> None:
        self._annotations = list(annotations)
        self._render()

    def set_current_line(self, line: int, anchor: str) -> None:
        self._current_line = line
        self._current_anchor = anchor
        self.line_label.set_text(f"为第 {line + 1} 行添加批注")
        self.anchor_label.set_text(anchor.strip()[:60] or "（空行）")

    def focus_entry(self) -> None:
        self.entry.grab_focus()

    def _render(self) -> None:
        while (child := self.listbox.get_first_child()) is not None:
            self.listbox.remove(child)
        self.count_label.set_text(
            f"批注 · {len(self._annotations)}" if self._annotations else "批注"
        )
        for a in self._annotations:
            self.listbox.append(self._row(a))

    def _row(self, a: ann_mod.Annotation) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_top(4)
        box.set_margin_bottom(4)
        box.set_margin_start(8)
        box.set_margin_end(8)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        top.append(Gtk.Label(label=f"第 {a.line + 1} 行", css_classes=["heading", "caption"],
                             xalign=0))
        if a.anchor.strip():
            snippet = a.anchor.strip()[:40]
            top.append(Gtk.Label(
                label=snippet + ("…" if len(a.anchor.strip()) > 40 else ""),
                xalign=0, hexpand=True, css_classes=["dim-label", "caption"],
                ellipsize=Pango.EllipsizeMode.END,
            ))
        else:
            top.append(Gtk.Label(label="", hexpand=True))
        jump_btn = Gtk.Button(icon_name="go-jump-symbolic", tooltip_text="跳转到该行",
                              css_classes=["flat"])
        jump_btn.connect("clicked", lambda *_b, item=a: self._on_jump(item.line))
        top.append(jump_btn)
        del_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="删除批注",
                             css_classes=["flat"])
        del_btn.connect("clicked", lambda *_b, item=a: self._on_delete(item.id))
        top.append(del_btn)
        box.append(top)

        text = Gtk.Label(label=a.text, xalign=0, wrap=True,
                         wrap_mode=Pango.WrapMode.WORD_CHAR)
        box.append(text)

        edit_btn = Gtk.Button(label="编辑备注", css_classes=["flat"])
        edit_btn.set_halign(Gtk.Align.START)
        edit_btn.connect("clicked", self._on_edit_clicked, a)
        box.append(edit_btn)
        return box

    def _on_add_clicked(self, *_args) -> None:
        text = self.entry.get_text().strip()
        if not text:
            return
        self.entry.set_text("")
        page = self.window._current_page()
        if page is not None:
            self.window._on_annotation_add(page, self._current_line, self._current_anchor, text)

    def _on_jump(self, line: int) -> None:
        page = self.window._current_page()
        if page is not None:
            self.window._on_annotation_jump(page, line)

    def _on_delete(self, ann_id: str) -> None:
        page = self.window._current_page()
        if page is not None:
            self.window._on_annotation_delete(page, ann_id)

    def _on_edit_clicked(self, *_args, a: ann_mod.Annotation) -> None:
        entry = Gtk.Entry(text=a.text, activates_default=True)
        dlg = Adw.AlertDialog(heading="编辑批注", body=f"第 {a.line + 1} 行")
        dlg.set_extra_child(entry)
        dlg.add_response("cancel", "取消")
        dlg.add_response("ok", "保存")
        dlg.set_default_response("ok")
        dlg.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dlg.connect("response", self._on_edit_response, a, entry)
        dlg.present(self.window)
        self._edit_dialog = dlg

    def _on_edit_response(self, dlg, response, a: ann_mod.Annotation, entry: Gtk.Entry) -> None:
        if response != "ok":
            return
        text = entry.get_text().strip()
        if text and text != a.text:
            page = self.window._current_page()
            if page is not None:
                self.window._on_annotation_edit(page, a.id, text)
