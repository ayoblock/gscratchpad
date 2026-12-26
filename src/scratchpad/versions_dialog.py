"""版本历史：快照列表弹框 + 版本对比窗口。

- VersionsDialog：列出某文档的全部快照（时间倒序），支持「对比」「恢复」。
- VersionDiffWindow：当前内容 ↔ 选中快照的双栏只读 diff，复用 compare 的
  配色与 compare_diff 的对齐行表；只看差异 / 跳转差异 / 滚动联动由
  diff_nav.DiffNavController 提供（1.18.43，与文档对比窗口共用）。
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gtk  # noqa: E402

from . import compare_diff  # noqa: E402
from . import versions as _versions  # noqa: E402
from .compare import _COLORS, _rgba  # noqa: E402
from .diff_nav import DiffNavController  # noqa: E402


def _human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1024 / 1024:.1f} MB"


class VersionDiffWindow(Adw.Window):
    """当前内容 ↔ 快照 双栏只读 diff（左侧=当前，右侧=快照）。"""

    def __init__(self, parent_window, *, left_text: str, right_text: str,
                 left_label: str, right_label: str) -> None:
        super().__init__(
            transient_for=parent_window,
            title="版本对比",
            default_width=1100,
            default_height=700,
        )
        self._dark = Adw.StyleManager.get_default().get_dark()

        header = Adw.HeaderBar()
        self._title = Adw.WindowTitle(title="版本对比", subtitle=f"{left_label} ↔ {right_label}")
        header.set_title_widget(self._title)
        # 不手动加关闭按钮：Adw.Window 的 CSD 标题栏右侧自带系统关闭按钮，
        # 再 pack_end 一个会出现两个 X（与设置弹框 1.18.38 同款问题）。

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.append(header)

        area = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, hexpand=True, vexpand=True)
        self.left_view = self._make_view()
        self.right_view = self._make_view()
        left_scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        left_scroller.set_child(self.left_view)
        right_scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        right_scroller.set_child(self.right_view)
        area.append(left_scroller)
        area.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        area.append(right_scroller)
        root.append(area)

        self._nav = DiffNavController(
            self.left_view, self.right_view, left_scroller, right_scroller
        )
        header.pack_start(self._nav.controls)
        self._install_keys()

        self._result = compare_diff.build_diff(left_text, right_text)
        self._apply_tags()
        self._nav.set_result(self._result)
        self._title.set_subtitle(f"{left_label} ↔ {right_label} · {self._result.summary}")
        self.set_content(root)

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

    def _make_view(self) -> Gtk.TextView:
        return Gtk.TextView(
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

    def _apply_tags(self) -> None:
        palette = _COLORS["dark" if self._dark else "light"]
        for view in (self.left_view, self.right_view):
            buf = view.get_buffer()
            table = buf.get_tag_table()
            for kind, rgba in palette.items():
                if table.lookup(kind) is None:
                    buf.create_tag(kind, background_rgba=_rgba(rgba))


class VersionsDialog(Adw.Dialog):
    """快照列表。回调由宿主窗口注入：

    - on_compare(path)：打开版本对比窗口
    - on_restore(path)：把快照内容恢复到编辑器（宿主负责恢复前再拍快照）
    """

    def __init__(self, *, doc_title: str, on_compare, on_restore) -> None:
        super().__init__()
        self._on_compare = on_compare
        self._on_restore = on_restore
        self._doc_title = doc_title

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(
            Adw.WindowTitle(title="版本历史", subtitle=f"{doc_title} · 手动保存时自动生成快照")
        )
        toolbar.add_top_bar(header)

        self.listbox = Gtk.ListBox(css_classes=["navigation-sidebar", "outline-list"])
        self.listbox.set_selection_mode(Gtk.SelectionMode.NONE)

        scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        scroller.set_child(self.listbox)
        toolbar.set_content(scroller)
        self.set_child(toolbar)
        self.set_content_width(560)
        self.set_content_height(520)

    # ------------------------------------------------------------------ 数据

    def refresh(self, items: list[_versions.VersionInfo]) -> None:
        child = self.listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.listbox.remove(child)
            child = nxt

        if not items:
            empty = Gtk.Label(
                label="暂无快照\n手动保存（Ctrl+S 写回本机文件）后自动生成，\n内容未变化时不重复记录",
                css_classes=["dim-label"],
                justify=Gtk.Justification.CENTER,
                margin_top=24,
                margin_bottom=24,
            )
            row = Gtk.ListBoxRow(selectable=False, activatable=False)
            row.set_child(empty)
            self.listbox.append(row)
            return

        for item in items:
            self.listbox.append(self._build_row(item))

    def _build_row(self, item: _versions.VersionInfo) -> Gtk.ListBoxRow:
        box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
            margin_start=10,
            margin_end=10,
            margin_top=4,
            margin_bottom=4,
        )
        text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
        ts = Gtk.Label(label=item.ts_label, xalign=0)
        meta = Gtk.Label(
            label=_human_size(item.size),
            xalign=0,
            css_classes=["dim-label", "caption"],
        )
        text_col.append(ts)
        text_col.append(meta)
        box.append(text_col)

        cmp_btn = Gtk.Button(label="对比", css_classes=["flat"], valign=Gtk.Align.CENTER)
        cmp_btn.connect("clicked", lambda *_b, p=item.path: self._on_compare(p))
        box.append(cmp_btn)

        restore_btn = Gtk.Button(
            label="恢复", css_classes=["flat", "suggested-action"], valign=Gtk.Align.CENTER
        )
        restore_btn.connect("clicked", lambda *_b, p=item.path: self._confirm_restore(p))
        box.append(restore_btn)

        row = Gtk.ListBoxRow(selectable=False, activatable=False)
        row.set_child(box)
        return row

    def _confirm_restore(self, path) -> None:
        dlg = Adw.MessageDialog(
            heading="恢复此版本？",
            body=(
                f"将用 {path.name} 的内容替换当前编辑器内容。\n"
                "恢复前会先把当前内容拍一份快照，可在版本历史中找回。"
            ),
        )
        dlg.add_response("cancel", "取消")
        dlg.add_response("restore", "恢复")
        dlg.set_response_appearance("restore", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.connect("response", lambda _d, resp: self._do_restore(resp, path))
        dlg.present(self)

    def _do_restore(self, response: str, path) -> None:
        if response != "restore":
            return
        try:
            text: str | None = _versions.read_version(path)
        except OSError:
            text = None  # 宿主窗口据 None 弹错误 toast
        self._on_restore(path, text)
