"""自用行 / 段批注（审阅备注）弹框（1.18.50）。

- 顶部输入区为当前光标行添加批注（锚点 = 该行原文片段）；
- 列表逐条显示行号、锚点摘要、备注与时间，支持编辑 / 删除 / 跳转到该行；
- 不手动加关闭按钮：Adw.Dialog 自带 CSD 关闭钮（避免双 X）；
- 所有变更通过回调交给宿主窗口落地到 Store，弹框本身不触碰数据库。
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk, Pango  # noqa: E402

from . import annotations as ann_mod  # noqa: E402


class AnnotationsDialog(Adw.Dialog):
    def __init__(
        self,
        *,
        annotations: list[ann_mod.Annotation],
        current_line: int,
        current_anchor: str,
        doc_title: str,
        on_add,
        on_edit,
        on_delete,
        on_jump,
    ) -> None:
        super().__init__()
        self.set_title("批注")
        self.set_content_width(560)
        self._on_add = on_add
        self._on_edit = on_edit
        self._on_delete = on_delete
        self._on_jump = on_jump
        self._annotations = list(annotations)
        self._current_line = current_line
        self._current_anchor = current_anchor

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self._title = Adw.WindowTitle(title="批注", subtitle=doc_title)
        header.set_title_widget(self._title)
        toolbar.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        body.set_margin_top(14)
        body.set_margin_bottom(12)
        body.set_margin_start(16)
        body.set_margin_end(16)

        # ---- 新增区
        add_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._line_label = Gtk.Label(
            label=f"为第 {current_line + 1} 行添加批注",
            xalign=0,
            css_classes=["heading"],
        )
        add_box.append(self._line_label)
        preview = current_anchor.strip()[:80] or "（空行）"
        self._anchor_label = Gtk.Label(
            label=(preview + ("…" if len(current_anchor.strip()) > 80 else "")),
            xalign=0,
            css_classes=["dim-label"],
            ellipsize=Pango.EllipsizeMode.END,
        )
        add_box.append(self._anchor_label)
        self._entry = Gtk.TextView()
        self._entry.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._entry.set_size_request(-1, 64)
        self._entry.set_css_classes(["annotation-entry"])
        frame = Gtk.Frame()
        frame.set_child(self._entry)
        # GTK4 的 Gtk.TextView 无 placeholder API，用叠放的 dim-label 实现占位提示
        self._placeholder = Gtk.Label(
            label="输入审阅备注…",
            xalign=0,
            css_classes=["dim-label"],
        )
        self._placeholder.set_can_target(False)
        self._placeholder.set_halign(Gtk.Align.START)
        self._placeholder.set_valign(Gtk.Align.START)
        self._placeholder.set_margin_top(8)
        self._placeholder.set_margin_start(8)
        overlay = Gtk.Overlay()
        overlay.set_child(frame)
        overlay.add_overlay(self._placeholder)
        self._entry.get_buffer().connect("changed", self._on_entry_changed)
        add_box.append(overlay)

        add_btn = Gtk.Button(label="添加批注", css_classes=["suggested-action"])
        add_btn.set_halign(Gtk.Align.END)
        add_btn.connect("clicked", self._on_add_clicked)
        add_box.append(add_btn)
        body.append(add_box)

        body.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        self._count_label = Gtk.Label(label="", xalign=0, css_classes=["dim-label"])
        body.append(self._count_label)

        self._listbox = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self._listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True, min_content_height=220)
        scroller.set_child(self._listbox)
        body.append(scroller)

        toolbar.set_content(body)
        self.set_child(toolbar)
        self._render()

    def set_annotations(self, annotations: list[ann_mod.Annotation]) -> None:
        self._annotations = list(annotations)
        self._render()

    def set_current_line(self, line: int, anchor: str) -> None:
        self._current_line = line
        self._current_anchor = anchor
        self._line_label.set_label(f"为第 {line + 1} 行添加批注")
        self._anchor_label.set_label(anchor.strip()[:80] or "（空行）")

    def focus_entry(self) -> None:
        self._entry.grab_focus()

    def _render(self) -> None:
        child = self._listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._listbox.remove(child)
            child = nxt
        self._count_label.set_text(
            f"本笔记共 {len(self._annotations)} 条批注" if self._annotations else "暂无批注"
        )
        for a in self._annotations:
            self._listbox.append(self._row(a))

    def _row(self, a: ann_mod.Annotation) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top.append(Gtk.Label(label=f"第 {a.line + 1} 行", css_classes=["heading"], xalign=0))
        if a.anchor.strip():
            snippet = a.anchor.strip()[:60]
            top.append(
                Gtk.Label(
                    label=snippet + ("…" if len(a.anchor.strip()) > 60 else ""),
                    xalign=0,
                    hexpand=True,
                    css_classes=["dim-label"],
                    ellipsize=Pango.EllipsizeMode.END,
                )
            )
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

    def _on_entry_changed(self, buf) -> None:
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        self._placeholder.set_visible(not text)

    def _on_add_clicked(self, *_args) -> None:
        buf = self._entry.get_buffer()
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False).strip()
        if not text:
            return
        buf.set_text("")
        self._on_add(self._current_line, self._current_anchor, text)

    def _on_edit_clicked(self, *_args, a: ann_mod.Annotation) -> None:
        entry = Gtk.Entry(text=a.text, activates_default=True)
        dlg = Adw.AlertDialog(heading="编辑批注", body=f"第 {a.line + 1} 行")
        dlg.set_extra_child(entry)
        dlg.add_response("cancel", "取消")
        dlg.add_response("ok", "保存")
        dlg.set_default_response("ok")
        dlg.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dlg.connect("response", self._on_edit_response, a, entry)
        dlg.present(self)
        self._edit_dialog = dlg

    def _on_edit_response(self, dlg, response, a: ann_mod.Annotation, entry: Gtk.Entry) -> None:
        if response != "ok":
            return
        text = entry.get_text().strip()
        if text and text != a.text:
            self._on_edit(a.id, text)
