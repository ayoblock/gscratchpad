"""行号折叠箭头 GUI 测试（1.18.28）：gutter ▸/▾ 点击激活链路。

背景（1.18.27 缺陷，两个叠加的根因）：
- 本机 GtkSourceView 5.18（GTK4）的 GutterRendererText widget measure
  恒为 0，渲染器被分配 0 宽度：箭头被裁掉且点击区域为 0。修复 =
  width-request 显式撑列宽。
- activate vfunc 分发签名是 (iter, area, button, state, n_presses) 五参，
  三参签名接收会抛 TypeError 被 GTK 吞掉。修复 = 五参签名。
另：Gutter 升序从左到右，内置行号渲染器为 -30（LINES），箭头列用 -35
保证在行号左侧。

覆盖：
- 渲染器挂入左 gutter 且实测分配宽度 > 0（gutter 总宽随之增长）
- do_activate 五参分发可折叠（buffer 行数减少、is_folded_at=True）
- 再激活可展开（恢复原行数、is_folded_at=False）
- query_activatable 显式返回 True（可点击区域判定）
- 折叠状态下 snapshot_text 落盘仍为全文（核心不变量 3）
"""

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

from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-fold-gutter-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")

MD = "# 一\n\n正文甲\n\n## 二\n\n正文乙\n\n### 三\n\n正文丙\n"


class FoldGutterTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["fold-gutter-test"])

    def finish(self) -> None:
        print(json.dumps(self.out, ensure_ascii=False), flush=True)
        self.w().close()

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    # ------------------------------------------------------------------ steps

    def s0_setup(self) -> None:
        self.page = self.w().new_tab("md")
        self.page.buffer.set_text(MD)
        self.at(0.7, self.s1_gutter_bound)

    def s1_gutter_bound(self) -> None:
        page = self.page
        renderer = page._fold_renderer
        gutter = page.view.get_gutter(Gtk.TextWindowType.LEFT)
        self.out["renderer_bound_to_view"] = (
            renderer.get_view() is page.view
        )
        self.out["buffer_lines_initial"] = page.buffer.get_line_count()
        self.out["foldable_headings"] = [
            ln for ln in range(page.buffer.get_line_count())
            if page._folding.is_foldable(ln)
        ]
        # 渲染器实测分配宽度必须 > 0（width-request 撑列宽）
        self.out["renderer_allocated_width"] = renderer.get_width()
        # 左 gutter 宽度包含箭头列；remove 后需要等一帧才重新布局
        self.out["gutter_width_with_fold"] = gutter.get_width()
        gutter.remove(renderer)
        self.at(0.3, self.s1b_gutter_without_fold)

    def s1b_gutter_without_fold(self) -> None:
        page = self.page
        renderer = page._fold_renderer
        gutter = page.view.get_gutter(Gtk.TextWindowType.LEFT)
        self.out["gutter_width_without_fold"] = gutter.get_width()
        gutter.insert(renderer, -35)
        self.out["gutter_reinsert_ok"] = renderer.get_view() is page.view
        self.at(0.3, self.s2_activate_fold)

    def s2_activate_fold(self) -> None:
        """按 C 层点击分发的五参签名调用 activate：应折叠「一」区块。"""
        page = self.page
        engine = page._folding
        renderer = page._fold_renderer
        self.out["gutter_width_grew"] = (
            self.out["gutter_width_with_fold"] > self.out["gutter_width_without_fold"]
        )
        _, iter0 = page.buffer.get_iter_at_line(0)
        area = Gdk.Rectangle()
        area.x = area.y = area.width = area.height = 0
        self.out["query_activatable"] = bool(
            renderer.query_activatable(iter0, area)
        )
        self.out["activate_returns"] = bool(
            renderer.activate(iter0, area, 0, 0, 1)  # button, state, n_presses
        )
        self.out["folded_after_activate"] = engine.is_folded_at(0)
        self.out["buffer_lines_folded"] = page.buffer.get_line_count()
        self.at(0.2, self.s3_activate_unfold)

    def s3_activate_unfold(self) -> None:
        """再次 activate 同一行：应展开恢复原行数。"""
        page = self.page
        engine = page._folding
        renderer = page._fold_renderer
        _, iter0 = page.buffer.get_iter_at_line(0)
        area = Gdk.Rectangle()
        area.x = area.y = area.width = area.height = 0
        renderer.activate(iter0, area, 0, 0, 1)
        self.out["folded_after_second_activate"] = engine.is_folded_at(0)
        self.out["buffer_lines_restored"] = (
            page.buffer.get_line_count() == self.out["buffer_lines_initial"]
        )
        self.at(0.2, self.s4_save_expands)

    def s4_save_expands(self) -> None:
        """折叠状态下 snapshot_text 落盘仍为全文（核心不变量 3）。"""
        page = self.page
        _, iter0 = page.buffer.get_iter_at_line(0)
        area = Gdk.Rectangle()
        area.x = area.y = area.width = area.height = 0
        page._fold_renderer.activate(iter0, area, 0, 0, 1)
        self.out["folded_before_snapshot"] = page._folding.is_folded_at(0)
        self.out["snapshot_is_full_text"] = (
            page.snapshot_text() == MD
        )
        self.at(0.2, self.finish)


if __name__ == "__main__":
    FoldGutterTest().run()
