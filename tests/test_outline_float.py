"""右侧大纲浮层 GUI 冒烟测试（1.18.5，方案 A）。

覆盖（用户拍板：互斥 / 跳转不收起 / F8）：
- 标题栏「大纲」开关（排在 Aa 左侧、默认关闭、F8 加速键）
- 开关链路：打开 → 右侧浮层显示 + 左侧边栏自动收起（互斥）
- 大纲数据：md 页标题行数与层级占位；非 md 页占位提示
- 点击标题跳转正文且浮层不收起
- 关闭链路：再点开关收回；开侧栏也自动收大纲（互斥另一向）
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

from gi.repository import Gio, GLib, Gtk  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-outline-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")


class OutlineFloatTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["outline-float-test"])

    def finish(self) -> None:
        print(json.dumps(self.out, ensure_ascii=False), flush=True)
        self.w().close()

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    # ------------------------------------------------------------------ steps

    def s0_setup(self) -> None:
        w = self.w()
        self.page = w.new_tab("md")
        self.page.buffer.set_text("# 一级\n\n正文。\n\n## 二级\n\n更多。\n\n### 三级\n")

        # 结构断言
        toggle = getattr(w, "outline_toggle", None)
        self.out["outline_toggle"] = isinstance(toggle, Gtk.ToggleButton)
        self.out["toggle_default_off"] = not toggle.get_active()
        self.out["panel_exists"] = isinstance(
            getattr(w, "outline_panel", None), Gtk.Box
        )
        self.out["reveal_default_off"] = not w.outline_visible()
        self.out["accel_f8"] = bool(self.app.get_accels_for_action("win.toggle-outline"))
        self.at(0.6, self.s1_position)

    def s1_position(self) -> None:
        """布局稳定后测开关位置：大纲 x < Aa x < 主题 x。"""
        w = self.w()
        header = w.outline_toggle.get_parent()
        _oko, ro = Gtk.Widget.compute_bounds(w.outline_toggle, header)
        _okm, rm = Gtk.Widget.compute_bounds(w.md_toggle, header)
        _okt, rt = Gtk.Widget.compute_bounds(w.theme_button, header)
        self.out["toggle_left_of_aa"] = (
            ro.origin.x < rm.origin.x < rt.origin.x
        )
        # 链路 A：先开侧边栏（为互斥测试铺垫）
        w.sidebar_button.set_active(True)
        self.at(0.5, self.s2_open_outline)

    def s2_open_outline(self) -> None:
        w = self.w()
        self.out["sidebar_open_first"] = w.sidebar_visible()
        # 打开大纲 → 互斥：侧边栏自动收起
        w.outline_toggle.set_active(True)
        self.at(0.6, self.s3_check_open)

    def s3_check_open(self) -> None:
        w = self.w()
        self.out["outline_visible_on_open"] = w.outline_visible()
        self.out["sidebar_closed_by_mutex"] = not w.sidebar_visible()
        self.out["sidebar_btn_deactivated"] = not w.sidebar_button.get_active()
        self.out["persist_on"] = w.store.get_meta("outline_visible") == "1"
        # 大纲数据：3 个标题
        rows = []
        i = 0
        while (row := w.outline_panel.list.get_row_at_index(i)) is not None:
            rows.append(row)
            i += 1
        self.out["panel_rows"] = len(rows)
        self.out["panel_count_label"] = w.outline_panel.count.get_text()
        # 点击第二个标题（## 二级，第 3 行 1-based）→ 跳转且不收起
        self.out["cursor_line_before"] = (
            self.page.buffer.get_iter_at_mark(self.page.buffer.get_insert()).get_line() + 1
        )
        if len(rows) >= 2:
            rows[1].emit("activate")
        self.out["cursor_line_after"] = (
            self.page.buffer.get_iter_at_mark(self.page.buffer.get_insert()).get_line() + 1
        )
        self.out["outline_kept_after_jump"] = w.outline_visible()
        # 链路 B：开侧边栏 → 大纲自动收起（互斥另一向）
        w.sidebar_button.set_active(True)
        self.at(0.5, self.s4_mutex_reverse)

    def s4_mutex_reverse(self) -> None:
        w = self.w()
        self.out["outline_closed_when_sidebar_opens"] = not w.outline_visible()
        self.out["outline_btn_deactivated"] = not w.outline_toggle.get_active()
        # 收侧边栏，再验证大纲重新打开 + 非 md 占位
        w.sidebar_button.set_active(False)
        w.outline_toggle.set_active(True)
        self.at(0.5, self.s5_non_md)

    def s5_non_md(self) -> None:
        w = self.w()
        self.out["outline_reopen_ok"] = w.outline_visible()
        # 切换到 TXT 格式 → 占位提示
        self.page.set_format("txt")
        w._outline_sig = None
        w._schedule_outline_refresh(0)
        self.at(0.5, self.s6_finish)

    def s6_finish(self) -> None:
        w = self.w()
        self.out["non_md_placeholder"] = w.outline_panel.count.get_text()
        self.out["non_md_hint"] = w.outline_panel.hint.get_text()
        # 关闭链路
        w.outline_toggle.set_active(False)
        self.out["closed_on_untoggle"] = not w.outline_visible()
        self.out["persist_off"] = w.store.get_meta("outline_visible") == "0"
        self.at(0.2, self.finish)


if __name__ == "__main__":
    OutlineFloatTest().run()
