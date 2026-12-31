"""独立设置弹框 + 菜单重组 GUI 冒烟测试（1.18.36）。

用法：/usr/bin/python3 tests/test_settings_dialog_gui.py
输出 JSON（ensure_ascii=False），全部断言键为 true 即通过。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "vendor"))

_local_gir = str(PROJECT / "vendor" / "gir" / "local")
_system_gir = "/usr/lib/x86_64-linux-gnu/girepository-1.0"
os.environ["GI_TYPELIB_PATH"] = os.pathsep.join([_local_gir, _system_gir])

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
gi.require_version("WebKit", "6.0")

from gi.repository import Gio, GLib  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402

TMP = tempfile.mkdtemp(prefix="gscratchpad-settings-test-")
os.environ["XDG_DATA_HOME"] = TMP


class SettingsDialogTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict = {}

    def s0_menu_and_open(self) -> None:
        w = self.app.window
        secs = w._menu_sections()
        standalone = [
            (c.label, c.action) for s in secs
            if not s.header and not s.search_only for c in s.items
        ]
        self.out["menu_headers"] = [s.title for s in secs if s.header]
        self.out["tail_rows"] = standalone[-3:]
        tool = [s for s in secs if s.title == "工具"][0]
        self.out["tool_first"] = tool.items[0].label
        self.out["settings_accel"] = w._accel_for("win.settings") == "Ctrl+,"

        # Ctrl+K 搜索命中具体设置项（search_only 组浏览态不出现、搜索态命中）
        cm = w.command_menu
        cm.rebuild()
        browse_labels = []
        ch = cm.listbox.get_first_child()
        while ch is not None:
            if type(ch).__name__ == "CommandRow":
                browse_labels.append(ch.command.label)
            ch = ch.get_next_sibling()
        self.out["browse_has_no_flat_settings"] = "自动换行（开 / 关）" not in browse_labels
        cm.search.set_text("自动换行")
        hits = []
        ch = cm.listbox.get_first_child()
        while ch is not None:
            if type(ch).__name__ == "CommandRow":
                hits.append((ch.command.action, ch.command.target))
            ch = ch.get_next_sibling()
        self.out["search_hits_word_wrap"] = hits == [("win.settings-focus", "word_wrap")]
        cm.search.set_text("")

        w.open_settings()
        dlg = w._settings_dialog
        self.out["dialog_type"] = type(dlg).__name__
        self.out["content_width"] = dlg.get_content_width() == 920
        sw = ac = 0
        def walk(node):
            nonlocal sw, ac
            t = type(node).__name__
            if t == "SwitchRow":
                sw += 1
            if t == "ComboRow":
                ac += 1
            ch = node.get_first_child()
            while ch is not None:
                walk(ch)
                ch = ch.get_next_sibling()
        walk(dlg)
        # 1.18.50：新增「默认打开模式」ComboRow（3 → 4）；Toggle 实为 11 项
        self.out["switch_rows"] = sw == 11
        self.out["combo_rows"] = ac == 4
        self.out["links"] = [ln.title for ln in w._settings_links()]
        self.out["focus_setting"] = dlg.focus_setting("word_wrap")
        GLib.timeout_add(600, self.s1_interact)

    def s1_interact(self) -> None:
        w = self.app.window
        dlg = w._settings_dialog
        # 无滚动溢出（横版免滚动）
        overflow = []
        def walk(node):
            if type(node).__name__ == "ScrolledWindow":
                a = node.get_vadjustment()
                overflow.append(a.get_upper() - a.get_page_size())
            ch = node.get_first_child()
            while ch is not None:
                walk(ch)
                ch = ch.get_next_sibling()
        walk(dlg)
        self.out["no_scroll_overflow"] = all(v <= 1 for v in overflow)

        # 开关直接反映状态并落盘
        row = dlg._rows["scroll_sync"]
        self.out["sync_initial_on"] = row.get_active() is True
        row.set_active(False)
        self.out["sync_off_applied"] = w._scroll_sync_on() is False
        self.out["sync_off_meta"] = w.store.get_meta("scroll_sync") == "0"
        row.set_active(True)
        self.out["sync_on_restored"] = w._scroll_sync_on() is True

        # 下拉反映枚举状态并落盘（主题 → 夜间）
        combo = dlg._rows["color_scheme"]
        combo.set_selected(2)
        self.out["theme_dark_meta"] = w.store.get_meta("color_scheme") == "dark"

        # 搜索命中的 win.settings-focus 动作能打开弹框并聚焦
        w.activate_action("win.settings-focus", GLib.Variant.new_string("word_wrap"))
        self.out["focus_action_reuses_dialog"] = w._settings_dialog is dlg
        print(json.dumps(self.out, ensure_ascii=False, indent=1), flush=True)
        self.app.quit()

    def run(self) -> None:
        GLib.idle_add(self.s0_menu_and_open)
        GLib.timeout_add(20000, self.app.quit)
        self.app.run(["gscratchpad-settings-test"])


if __name__ == "__main__":
    SettingsDialogTest().run()
