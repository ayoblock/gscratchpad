"""双栏对比共用控制器：只看差异 / 跳转差异 / 滚动联动（1.18.43）。

供 CompareWindow（文档对比）与 VersionDiffWindow（版本对比）复用：

- 头部控件：只看差异 ToggleButton（上下各 3 行 context，git -U 风格）、
  上一处/下一处差异按钮（循环回绕）、n/m 计数；
- 跳转：差异块按 compare_diff.extract_hunks 定位，跳转时按目标行 y 坐标
  同时定位两侧（对齐行表同索引行 y 一致），比比例联动精确；
- 滚动联动：两侧 vadjustment 按视口比例同步，回声抑制避免来回拉扯。

纯逻辑（hunk 提取 / 上下文过滤）在 compare_diff，便于无 GTK 单测。
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import Gtk  # noqa: E402

from .compare_diff import DiffResult, DiffRow, extract_hunks, filter_rows_context  # noqa: E402

_CONTEXT = 3  # 只看差异时保留的上下文行数


class DiffNavController:
    """持有一对只读 TextView + ScrolledWindow，提供差异导航与联动。"""

    def __init__(self, left_view: Gtk.TextView, right_view: Gtk.TextView,
                 left_scroller: Gtk.ScrolledWindow, right_scroller: Gtk.ScrolledWindow) -> None:
        self.left_view = left_view
        self.right_view = right_view
        self.left_adj = left_scroller.get_vadjustment()
        self.right_adj = right_scroller.get_vadjustment()
        self.left_adj.connect("value-changed", self._on_left_scrolled)
        self.right_adj.connect("value-changed", self._on_right_scrolled)

        self._result: DiffResult | None = None
        self._only_diff = False
        self._hunks: list[tuple[int, int]] = []
        self._pos = 0
        self._link_source: str | None = None

        self._build_controls()

    # ------------------------------------------------------------------ 头部控件

    def _build_controls(self) -> None:
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._only_btn = Gtk.ToggleButton(label="只看差异", css_classes=["flat"])
        self._only_btn.set_tooltip_text("只显示差异块及上下 3 行（git 风格）")
        self._only_btn.connect("toggled", self._on_only_toggled)
        bar.append(self._only_btn)

        self._prev_btn = Gtk.Button(label="↑", css_classes=["flat"])
        self._prev_btn.set_tooltip_text("上一处差异（Alt+↑）")
        self._prev_btn.connect("clicked", lambda *_b: self.jump(-1))
        bar.append(self._prev_btn)

        self._next_btn = Gtk.Button(label="↓", css_classes=["flat"])
        self._next_btn.set_tooltip_text("下一处差异（Alt+↓）")
        self._next_btn.connect("clicked", lambda *_b: self.jump(1))
        bar.append(self._next_btn)

        self._count = Gtk.Label(label="", css_classes=["dim-label", "caption"])
        self._count.set_valign(Gtk.Align.CENTER)
        bar.append(self._count)

        self.controls: Gtk.Widget = bar

    # ------------------------------------------------------------------ 数据

    def set_result(self, result: DiffResult) -> None:
        """载入一份对齐 diff 结果并渲染；重置跳转位置、归位滚动到顶。"""
        self._result = result
        self._render_current()

    def _render_current(self) -> None:
        if self._result is None:
            return
        if self._only_diff:
            left, right = filter_rows_context(self._result, _CONTEXT)
        else:
            left, right = self._result.left, self._result.right
        self._render(self.left_view.get_buffer(), left)
        self._render(self.right_view.get_buffer(), right)
        self._hunks = extract_hunks(left)
        self._pos = 0
        self._update_count()
        self._scroll_rows(0.0)

    def _on_only_toggled(self, btn: Gtk.ToggleButton) -> None:
        self._only_diff = btn.get_active()
        self._render_current()

    def _update_count(self) -> None:
        n = len(self._hunks)
        has = n > 0
        self._prev_btn.set_sensitive(has)
        self._next_btn.set_sensitive(has)
        self._count.set_label(f"{self._pos + 1}/{n}" if has else "无差异")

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

    # ------------------------------------------------------------------ 跳转差异

    def jump(self, delta: int) -> None:
        """跳到上/下一处差异；到头循环回绕（Q2A）。"""
        n = len(self._hunks)
        if n == 0:
            return
        self._pos = (self._pos + delta) % n
        start, _end = self._hunks[self._pos]
        self._scroll_to_row(start)
        self._update_count()

    def _scroll_to_row(self, row_idx: int) -> None:
        """按目标行 y 坐标把该行滚到视口中部，两侧同步（回声抑制）。"""
        self._link_source = "jump"
        try:
            for view, adj in ((self.left_view, self.left_adj),
                              (self.right_view, self.right_adj)):
                buf = view.get_buffer()
                line = min(row_idx, max(0, buf.get_line_count() - 1))
                # PyGObject(GTK4) 的 get_iter_at_line 返回 (ok, iter) 元组
                res = buf.get_iter_at_line(line)
                it = res[1] if isinstance(res, tuple) else res
                y, h = view.get_line_yrange(it)
                center = y - max(0.0, (adj.get_page_size() - h) / 2)
                self._set_scroll(adj, center)
        finally:
            self._link_source = None

    # ------------------------------------------------------------------ 滚动联动

    @staticmethod
    def _set_scroll(adj: Gtk.Adjustment, value: float) -> None:
        span = max(0.0, adj.get_upper() - adj.get_page_size())
        adj.set_value(min(span, max(0.0, value)))

    def _scroll_rows(self, value: float) -> None:
        self._link_source = "jump"
        try:
            self._set_scroll(self.left_adj, value)
            self._set_scroll(self.right_adj, value)
        finally:
            self._link_source = None

    def _link(self, src: Gtk.Adjustment, dst: Gtk.Adjustment, who: str) -> None:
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
