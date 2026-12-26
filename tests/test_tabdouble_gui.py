"""双击标签页滚动回文档顶部 GUI 冒烟测试。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
gi.require_version("WebKit", "6.0")

from gi.repository import Gio, GLib, Gtk  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-tabdouble-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")


class TabDoubleTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(20000, self.app.quit)
        self.app.run(["tabdouble-gui-test"])

    def finish(self) -> None:
        print(json.dumps(self.out, ensure_ascii=False), flush=True)
        self.w().close()

    def w(self):
        return self.app.window

    def scroll_value(self) -> float:
        return self.page.source_scroller.get_vadjustment().get_value()

    def emit_click(self, n_press: int, x: float, y: float) -> None:
        self.w()._tab_click.emit("released", n_press, x, y)

    def tab_center(self) -> tuple[float, float]:
        def tabs(node):
            for c in list(node.observe_children()):
                if type(c).__name__ == "AdwTab":
                    yield c
                elif isinstance(c, Gtk.Widget):
                    yield from tabs(c)
        tab = next(tabs(self.w().tabbar))
        ok, r = Gtk.Widget.compute_bounds(tab, self.w().tabbar)
        return r.origin.x + r.size.width / 2, r.origin.y + r.size.height / 2

    def s0_setup(self) -> None:
        w = self.w()
        self.page = w.new_tab("md")
        b = self.page.buffer
        b.set_text("\n".join(f"line {i}" for i in range(1, 201)))
        b.place_cursor(b.get_iter_at_offset(b.get_char_count()))
        self.at(0.2, self.s1_scroll)

    def s1_scroll(self) -> None:
        adj = self.page.source_scroller.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        self.out["scrolled_down"] = self.scroll_value() > 100
        pos_before = self.page.cursor_position()
        x, y = self.tab_center()
        self.out["tab_center_found"] = x > 0 and y > 0

        # 单击不回顶
        self.emit_click(1, x, y)
        self.out["single_click_no_scroll"] = self.scroll_value() > 100
        # 双击标签页 → 平滑滚动回顶（中途仍在滚动、约 300ms 后归零），光标不变
        self.emit_click(2, x, y)
        self.at(0.06, self.s2_animating)
        self._pos_before = pos_before
        self._tab_xy = (x, y)

    def s2_animating(self) -> None:
        v = self.scroll_value()
        self.out["double_click_animating"] = v > 1  # 60ms 时尚未归零 → 是滚动不是跳变
        self.at(0.4, self.s3_done)

    def s3_done(self) -> None:
        self.out["double_click_top"] = self.scroll_value() <= 1
        self.out["cursor_unchanged"] = self.page.cursor_position() == self._pos_before
        self.out["focus_editor"] = self.page.view.has_focus()
        # 双击标签栏空白（y=0 属标签栏上缘，非标签本体）不回顶
        adj = self.page.source_scroller.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        x, y = self._tab_xy
        self.emit_click(2, 2.0, 1.0)
        self.out["blank_area_no_scroll"] = self.scroll_value() > 100
        self.at(0.2, self.finish)

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])


if __name__ == "__main__":
    TabDoubleTest().run()
