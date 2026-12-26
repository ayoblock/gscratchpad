"""大纲折叠 GUI 测试（1.18.23）：左栏大纲页 + 右侧大纲浮层共享折叠状态。

覆盖：
- 两处顶部行均有「- 全折」「+ 全展」按钮，图标为 - / +，且在栏宽内不溢出
- 单节点 - / + 折叠/展开只隐藏后代，且两处视图同步
- 全折 / 全展在任一视图触发都同步作用到另一视图
- 折叠后点击父标题仍能跳转正文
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

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-outline-fold-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")

MD = (
    "# 一\n\n正文\n\n"
    "## 二\n\n更多\n\n"
    "### 三\n\n更深\n\n"
    "## 二\n\n并列同名\n\n"
    "#### 四\n\n叶\n\n"
    "# 五\n\n## 六\n"
)


def _rows(listbox) -> list:
    rows = []
    i = 0
    while (row := listbox.get_row_at_index(i)) is not None:
        rows.append(row)
        i += 1
    return rows


def _texts(listbox) -> list[str]:
    return [r.heading.text for r in _rows(listbox) if getattr(r, "heading", None)]


def _signs(listbox) -> list[str]:
    return [r.toggle_btn.get_label() for r in _rows(listbox) if r.toggle_btn]


def _btn_text(btn) -> str:
    """取按钮内两个 label 的文本（图标 + 文案）。"""
    box = btn.get_child()
    labels = []
    child = box.get_first_child()
    while child is not None:
        labels.append(child.get_text())
        child = child.get_next_sibling()
    return "".join(labels)


class OutlineFoldTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["outline-fold-test"])

    def finish(self) -> None:
        print(json.dumps(self.out, ensure_ascii=False), flush=True)
        self.w().close()

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    def _views(self):
        w = self.w()
        return w.sidebar, w.outline_panel

    def _sync(self, key: str) -> None:
        sb, panel = self._views()
        self.out[key] = _texts(sb.outline_list) == _texts(panel.outline_list)
        self.out[key + "_signs"] = _signs(sb.outline_list) == _signs(panel.outline_list)

    # ------------------------------------------------------------------ steps

    def s0_setup(self) -> None:
        w = self.w()
        self.page = w.new_tab("md")
        self.page.buffer.set_text(MD)
        w.outline_toggle.set_active(True)
        self.at(0.7, self.s1_initial)

    def s1_initial(self) -> None:
        w = self.w()
        sb, panel = self._views()
        self.out["buttons_exist"] = all(
            isinstance(getattr(v, "outline_collapse_btn", None), Gtk.Button)
            and isinstance(getattr(v, "outline_expand_btn", None), Gtk.Button)
            for v in (sb, panel)
        )
        self.out["collapse_labels"] = [
            _btn_text(v.outline_collapse_btn) for v in (sb, panel)
        ]
        self.out["expand_labels"] = [
            _btn_text(v.outline_expand_btn) for v in (sb, panel)
        ]
        self.out["all_headings"] = _texts(sb.outline_list)
        self.out["initial_signs"] = _signs(panel.outline_list)
        # 顶部按钮右缘不超出浮层宽度
        ok, r = Gtk.Widget.compute_bounds(panel.outline_expand_btn, w.outline_frame)
        ok2, r2 = Gtk.Widget.compute_bounds(w.outline_frame, w.outline_frame)
        self.out["buttons_fit_float"] = (
            ok and ok2 and r.origin.x + r.get_width() <= r2.origin.x + r2.get_width() + 1
        )
        self.at(0.2, self.s2_single_collapse)

    def s2_single_collapse(self) -> None:
        """浮层点第一个「-」→ 折叠「一」的后代，两处视图同步。"""
        panel = self.w().outline_panel
        rows = _rows(panel.outline_list)
        rows[0].toggle_btn.emit("clicked")
        self.out["after_single_texts"] = _texts(panel.outline_list)
        self.out["after_single_signs"] = _signs(panel.outline_list)
        self._sync("single_sync")
        self.at(0.2, self.s3_single_expand)

    def s3_single_expand(self) -> None:
        """左栏点「+」→ 展开「一」，两处视图同步。"""
        sb = self.w().sidebar
        rows = _rows(sb.outline_list)
        assert rows[0].toggle_btn.get_label() == "+"
        rows[0].toggle_btn.emit("clicked")
        self.out["after_expand_texts"] = _texts(sb.outline_list)
        self._sync("expand_sync")
        self.at(0.2, self.s4_collapse_all)

    def s4_collapse_all(self) -> None:
        """浮层点「- 全折」→ 两处视图只留顶层标题。"""
        panel = self.w().outline_panel
        panel.outline_collapse_btn.emit("clicked")
        self.out["after_all_collapse_texts"] = _texts(panel.outline_list)
        self.out["after_all_collapse_signs"] = _signs(panel.outline_list)
        self._sync("all_collapse_sync")
        # 折叠状态下点击父标题仍可跳转正文（「五」在第 15 行）
        rows = _rows(panel.outline_list)
        target = next((r for r in rows if r.heading.text == "五"), None)
        if target is not None:
            panel.outline_list.emit("row-activated", target)
        self.out["jump_line_after_collapsed"] = (
            self.page.buffer.get_iter_at_mark(self.page.buffer.get_insert()).get_line() + 1
        )
        self.at(0.2, self.s5_expand_all)

    def s5_expand_all(self) -> None:
        """左栏点「+ 全展」→ 两处视图恢复全部标题。"""
        sb = self.w().sidebar
        sb.outline_expand_btn.emit("clicked")
        self.out["after_all_expand_texts"] = _texts(sb.outline_list)
        self._sync("all_expand_sync")
        self.at(0.2, self.finish)


if __name__ == "__main__":
    OutlineFoldTest().run()
