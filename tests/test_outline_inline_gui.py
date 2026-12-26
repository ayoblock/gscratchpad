"""页内大纲栏（方案 B）GUI 测试。

覆盖四项拍板与跳转修复：
1. 左栏大纲页保留，页内大纲位于 EditorPage 内、真正挤压正文（非 Overlay 浮层）
2. 源码 / 分屏 / 预览三模式下页内大纲全显
3. 折叠态按标签独立（含全折/全展、单节点 -/+、两处视图同步）
4. 栏宽可拖拽且全局统一持久化
5. 点击 H2 精确跳到 H2（不跳到下一级 H3），点折叠开关不误触发跳转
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

from scratchpad.application import ScratchpadApp, _APP_CSS  # noqa: E402
from scratchpad.editor import MODE_PREVIEW, MODE_SOURCE, MODE_SPLIT  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-inline-outline-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")

MD_A = "# 一\n\n## 1.1\n\n### 1.1.1\n\n## 1.2\n\n# 二\n\n## 2.1\n\n### 2.1.1\n\n# 三\n"
MD_B = "# 甲\n\n## 甲一\n\n### 甲一一\n\n# 乙\n"


def _rows(listbox):
    out = []
    i = 0
    while (row := listbox.get_row_at_index(i)) is not None:
        out.append(row)
        i += 1
    return out


def _texts(listbox):
    return [r.heading.text for r in _rows(listbox) if hasattr(r, "heading")]


class OutlineInlineTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["outline-inline-test"])

    def finish(self) -> None:
        print(json.dumps(self.out, ensure_ascii=False), flush=True)
        self.w().close()

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    def _cursor_line(self, page) -> int:
        return page.buffer.get_iter_at_mark(page.buffer.get_insert()).get_line() + 1

    def _activate(self, page) -> None:
        """切换到指定标签页。"""
        self.w().tabview.set_selected_page(page.tab)

    # ------------------------------------------------------------------ steps

    def s0_setup(self) -> None:
        w = self.w()
        self.page_a = w.new_tab("md")
        self.page_a.buffer.set_text(MD_A)
        self.out["default_visible"] = w.outline_visible()
        self.out["inline_paned_in_editor"] = (
            self.page_a.outline_frame is not None
            and self.page_a.outline_frame.get_parent() is self.page_a.outline_paned
            and self.page_a.outline_paned.get_start_child() is self.page_a.paned
            and self.page_a.outline_paned.get_end_child() is self.page_a.outline_frame
        )
        self.out["no_overlay_float"] = not hasattr(w, "overlay")
        w.sidebar.show_view("outline")
        self.out["left_outline_view_kept"] = w.sidebar.shown_view() == "outline"
        # 无缝配色与去边框：外栏浅灰、页内大纲与正文同色、标签栏 .box 与分隔柄去线
        self.out["seamless_classes"] = (
            w.sidebar_frame.has_css_class("sidebar-dock")
            and self.page_a.outline_frame.has_css_class("outline-inline")
            and w.tabbar.has_css_class("scratchpad-tabbar")
        )
        self.out["seamless_css"] = (
            "background: @gs_sidebar_bg;" in _APP_CSS
            and "@define-color gs_editor_bg @view_bg_color;" in _APP_CSS
            and "tabbar.scratchpad-tabbar .box" in _APP_CSS
            and "tabbar.scratchpad-tabbar tab," in _APP_CSS
            and ".outline-inline {\n  background: @gs_editor_bg;" in _APP_CSS
            and "background-image: none;" in _APP_CSS
            and "tabbar.scratchpad-tabbar tabbox > separator" in _APP_CSS
            and "linear-gradient(" in _APP_CSS
        )
        self.at(0.7, self.s1_three_modes)

    def s1_three_modes(self) -> None:
        w = self.w()
        # 右侧大纲栏宽度真实分配，不得偶发占满整个窗口（_outline_pending_width 补偿）
        self.out["outline_not_covering_window"] = (
            self.page_a._outline_width_of() < self.page_a.outline_paned.get_width() // 2
            and self.page_a.source_box.get_width() > 300
        )
        visible = []
        for mode in (MODE_SOURCE, MODE_SPLIT, MODE_PREVIEW):
            w.set_mode(mode)
            visible.append(self.page_a.outline_frame.get_visible())
        self.out["three_modes_all_visible"] = all(visible)
        w.set_mode(MODE_SOURCE)
        self.page_b = w.new_tab("md")
        self.page_b.buffer.set_text(MD_B)
        self.at(0.7, self.s2_independent_fold)

    def s2_independent_fold(self) -> None:
        w = self.w()
        # B：全折（MD_B 4 个标题 → 剩顶层 2 个）
        self.page_b.outline_panel.outline_collapse_btn.emit("clicked")
        self.out["b_folded_count"] = len(_texts(self.page_b.outline_panel.outline_list))
        self.out["b_left_sync"] = (
            _texts(self.page_b.outline_panel.outline_list)
            == _texts(w.sidebar.outline_list)
        )
        # 切到 A：A 折叠态应独立（全展 8 个标题）
        self._activate(self.page_a)
        self.at(0.3, self.s2b_a_independent)

    def s2b_a_independent(self) -> None:
        w = self.w()
        self.out["a_unfolded_count"] = len(_texts(self.page_a.outline_panel.outline_list))
        # A：折「一」→ 隐藏 1.1 / 1.1.1 / 1.2，剩 5 个
        rows = _rows(self.page_a.outline_panel.outline_list)
        rows[0].toggle_btn.emit("clicked")
        self.out["a_after_fold_count"] = len(_texts(self.page_a.outline_panel.outline_list))
        self.out["a_left_sync"] = (
            _texts(self.page_a.outline_panel.outline_list)
            == _texts(w.sidebar.outline_list)
        )
        # 切回 B：B 仍全折
        self._activate(self.page_b)
        self.at(0.3, self.s2c_b_keeps_fold)

    def s2c_b_keeps_fold(self) -> None:
        w = self.w()
        self.out["b_keeps_own_fold"] = len(_texts(self.page_b.outline_panel.outline_list)) == 2
        # B 全展后切回 A：A 仍保持「一」折叠（5 个）
        self.page_b.outline_panel.outline_expand_btn.emit("clicked")
        self._activate(self.page_a)
        self.at(0.3, self.s2d_a_keeps_fold)

    def s2d_a_keeps_fold(self) -> None:
        self.out["a_keeps_own_fold"] = len(_texts(self.page_a.outline_panel.outline_list)) == 5
        self.at(0.2, self.s3_width_global)

    def s3_width_global(self) -> None:
        # 模拟拖拽 B 的右侧大纲分隔条，使大纲宽度 = 300（position = 总宽 - 300）
        paned = self.page_b.outline_paned
        paned.set_position(paned.get_width() - 300)
        self.at(0.2, self.s3b_width_check)

    def s3b_width_check(self) -> None:
        w = self.w()
        self.out["width_global_sync"] = (
            self.page_a._outline_width_of() == 300
            and self.page_b._outline_width_of() == 300
        )
        self.out["width_persisted"] = w.store.get_meta("inline_outline_width") == "300"
        self.at(0.2, self.s4_jump_exact)

    def s4_jump_exact(self) -> None:
        panel = self.page_a.outline_panel
        panel.outline_expand_btn.emit("clicked")
        rows = _rows(panel.outline_list)
        # H2「1.1」在第 3 行，点击后光标必须落在第 3 行而不是下一级 H3（第 5 行）
        target = next(r for r in rows if r.heading.text == "1.1")
        panel.outline_list.emit("row-activated", target)
        self.out["jump_h2_line"] = self._cursor_line(self.page_a)
        # H3「1.1.1」在第 5 行
        target3 = next(r for r in rows if r.heading.text == "1.1.1")
        panel.outline_list.emit("row-activated", target3)
        self.out["jump_h3_line"] = self._cursor_line(self.page_a)
        # 点折叠开关同帧触发的 row-activated 不应误跳转
        before = self._cursor_line(self.page_a)
        rows[0].toggle_btn.emit("clicked")
        panel.outline_list.emit("row-activated", rows[0])
        self.out["toggle_no_jump"] = self._cursor_line(self.page_a) == before
        self.at(0.2, self.s5_anim_start)

    # ------------------------------------------------------------------ 开/关动画（与外侧栏同款）

    def _anim_tick(self, _widget, _clock) -> bool:
        self._anim_samples.append(self.page_a.outline_paned.get_position())
        return True

    def s5_anim_start(self) -> None:
        w = self.w()
        self._anim_samples = []
        self._anim_token = self.page_a.outline_paned.add_tick_callback(self._anim_tick)
        w.outline_toggle.set_active(False)
        self.at(0.45, self.s6_anim_closed)

    def s6_anim_closed(self) -> None:
        self.page_a.outline_paned.remove_tick_callback(self._anim_token)
        self.out["anim_close_steps"] = len(set(self._anim_samples)) >= 3
        self.out["anim_closed_hidden"] = not self.page_a.outline_frame.get_visible()
        w = self.w()
        self._anim_samples = []
        self._anim_token = self.page_a.outline_paned.add_tick_callback(self._anim_tick)
        w.outline_toggle.set_active(True)
        self.at(0.45, self.s7_anim_opened)

    def s7_anim_opened(self) -> None:
        self.page_a.outline_paned.remove_tick_callback(self._anim_token)
        self.out["anim_open_steps"] = len(set(self._anim_samples)) >= 3
        self.out["anim_reopened_visible"] = self.page_a.outline_frame.get_visible()
        self.out["anim_restored_width"] = self.page_a._outline_width_of() == 300
        self.finish()


if __name__ == "__main__":
    OutlineInlineTest().run()
