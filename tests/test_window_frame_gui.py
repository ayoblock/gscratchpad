"""窗口框体控制 GUI 测试（1.18.27）。

覆盖：
- 菜单独立尾行：设置…（Ctrl+,）、关于 Inksolk → 退出；「工具」首项对比文档…；search_only 设置项表
- 全屏 F11：进入 / 退出
- 无边框 Ctrl+Alt+B：隐藏标题栏（内部 Adw.HeaderBar 即框体）、偏好持久化、恢复
- 高亮光标行：默认开（GtkSourceView 内置 current-line）、菜单开关生效、持久化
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

from gi.repository import Gio, GLib  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.window import SHORTCUTS  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-window-frame-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")


class WindowFrameTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["window-frame-test"])

    def w(self):
        return self.app.window

    def page(self):
        return self.w()._current_page()

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    def s0_setup(self) -> None:
        w = self.w()
        secs = w._menu_sections()
        standalone = [
            (c.label, c.action)
            for s in secs if not s.header and not s.search_only
            for c in s.items
        ]
        search_settings = [
            (c.target, c.action)
            for s in secs if s.search_only
            for c in s.items
        ]
        tool = [s for s in secs if s.title == "工具"][0]
        self.out["other_menu_items"] = standalone
        self.out["menu_order"] = (
            [s.title for s in secs if s.header]
            == ["文档", "编辑", "行操作", "视图", "工具"]
            and standalone[-3:] == [
                ("设置…", "win.settings"),
                ("关于 Inksolk", "app.about"),
                ("退出", "app.quit"),
            ]
            and tool.items[0].label == "对比文档…"
            and ("word_wrap", "win.settings-focus") in search_settings
            and ("scroll_sync", "win.settings-focus") in search_settings
            and w._accel_for("win.settings") == "Ctrl+,"
        )
        app = self.app
        self.out["accel_fullscreen_f11"] = "F11" in app.get_accels_for_action(
            "win.toggle-fullscreen"
        )
        self.out["accel_borderless_ctrl_alt_b"] = (
            "<Control><Alt>b" in app.get_accels_for_action("win.toggle-borderless")
        )
        texts = [t for _, items in SHORTCUTS for _, t in items]
        self.out["shortcuts_dialog_listed"] = (
            any("全屏模式" in t for t in texts)
            and any("无边框模式" in t for t in texts)
        )
        # 高亮光标行：默认开（action 状态 + 页面视图 + 偏好）
        self.out["highlight_default_on_action"] = (
            w._highlight_action.get_state().get_boolean()
        )
        self.out["highlight_default_on_view"] = (
            self.page() is not None
            and self.page().view.get_highlight_current_line()
        )
        self.out["highlight_meta_on"] = (
            w.store.get_meta("highlight_current_line", "1") != "0"
        )
        w.activate_action("win.toggle-borderless", None)
        self.at(0.4, self.s1_borderless_off)

    def s1_borderless_off(self) -> None:
        w = self.w()
        self.out["borderless_hides_header"] = not w._header.get_visible()
        self.out["borderless_persisted"] = w.store.get_meta("borderless") == "1"
        # 高亮开关：关
        w.activate_action("win.highlight-current-line", None)
        self.at(0.2, self.s2_highlight_off)

    def s2_highlight_off(self) -> None:
        w = self.w()
        self.out["highlight_off_action"] = (
            not w._highlight_action.get_state().get_boolean()
        )
        self.out["highlight_off_view"] = not self.page().view.get_highlight_current_line()
        self.out["highlight_meta_off"] = w.store.get_meta("highlight_current_line") == "0"
        # 恢复高亮 + 无边框复位
        w.activate_action("win.highlight-current-line", None)
        w.activate_action("win.toggle-borderless", None)
        self.at(0.3, self.s3_borderless_restored)

    def s3_borderless_restored(self) -> None:
        w = self.w()
        self.out["borderless_restores_header"] = w._header.get_visible()
        self.out["borderless_persist_cleared"] = w.store.get_meta("borderless") == "0"
        self.out["highlight_back_on_view"] = (
            self.page().view.get_highlight_current_line()
        )
        w.activate_action("win.toggle-fullscreen", None)
        self.at(0.4, self.s4_fullscreen_on)

    def s4_fullscreen_on(self) -> None:
        w = self.w()
        self.out["fullscreen_action_enters"] = w.is_fullscreen()
        w.activate_action("win.toggle-fullscreen", None)
        self.at(0.4, self.s5_fullscreen_off)

    def s5_fullscreen_off(self) -> None:
        self.out["fullscreen_action_exits"] = not self.w().is_fullscreen()
        print(json.dumps(self.out, ensure_ascii=False), flush=True)
        self.w().close()
        self.app.quit()


if __name__ == "__main__":
    WindowFrameTest().run()
