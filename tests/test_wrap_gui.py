"""自动换行开关端到端测试（修订六十，桌面 1.18.7）。

用法：/usr/bin/python3 tests/test_wrap_gui.py
输出 JSON（ensure_ascii=False），全部断言为 true 即通过。独立 APP_ID + 临时
XDG_DATA_HOME。

根因背景：Gtk.WrapMode.WORD 对无断点长串（URL / 路径等无空格内容）不折行；
开关开态用 WORD_CHAR（词边界优先、放不下的长串在字符处折行，普通文本观感
与 WORD 一致），关态 NONE（长行横向滚动）。

场景：
1. 动作注册（win.wrap-mode / win.toggle-wrap）+ 默认开 + meta word_wrap=1；
2. EditorPage 默认 WORD_CHAR；状态栏「换行」按钮存在且初始选中；
3. 关闭：所有已开页 NONE + meta=0 + 按钮未选中；
4. 新建标签继承关闭态（NONE）；
5. 布局证据：关闭时长串行高 ≤ 普通行高（单行）；开启后长串行高 > 普通行高
   （折成多行）——直接证明根因层（view wrap 模式）已修复；
6. 再开：meta=1、按钮重新选中、新标签恢复 WORD_CHAR。

注意：GTK 对未经验证的行给估算行高（NONE 模式实测长串行 17 < 普通行 21），
所以「未折行」判据是 token ≤ normal，不能判等；「已折行」判据 token > normal。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time as _time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "vendor"))
os.environ["GI_TYPELIB_PATH"] = os.pathsep.join(
    [str(PROJECT / "vendor" / "gir" / "local"), "/usr/lib/x86_64-linux-gnu/girepository-1.0"]
)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
gi.require_version("WebKit", "6.0")

from gi.repository import Gio, GLib, Gtk  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-wrap-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")

LONG_TOKEN = "A" * 400  # 无断点长串（无空格、无标点）
LAYOUT_TEXT = "普通行\n" + LONG_TOKEN + "\n普通行二\n"

_T0 = _time.monotonic()
_TRACE: list[str] = []


def _mark(msg: str) -> None:
    _TRACE.append(f"+{_time.monotonic() - _T0:.3f}s {msg}")


class WrapTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}
        self.page = None
        self.page2 = None
        self.printed = False

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(60000, self.app.quit)
        self.app.run(["wrap-test"])

    def finish(self) -> None:
        self.printed = True
        self.out["trace"] = "\n".join(_TRACE)
        print(json.dumps(self.out, ensure_ascii=False, default=str), flush=True)
        self.app.quit()

    # ------------------------------------------------------------------ 辅助

    def _line_height(self, page, line: int) -> int:
        ok, it = page.buffer.get_iter_at_line(line)
        assert ok, f"line {line} out of range"
        _y, h = page.view.get_line_yrange(it)
        return h

    def _layout_ready(self, page) -> bool:
        adj = page.source_scroller.get_vadjustment()
        return adj.get_page_size() > 0

    def _heights(self, page) -> dict:
        return {
            "normal": self._line_height(page, 0),
            "token": self._line_height(page, 1),
            "viewport": page.source_scroller.get_vadjustment().get_page_size(),
        }

    # ------------------------------------------------------------------ 场景

    def s0_setup(self) -> bool:
        w = self.app.window
        if w is None:
            # 窗口尚未创建完成：推迟一拍再试
            return GLib.timeout_add(200, self.s0_setup) and False
        self.page = w._current_page()
        self.page.buffer.set_text(LAYOUT_TEXT)
        _mark(f"s0 p1={int(self.page.view.get_wrap_mode())}")

        self.out["actions_registered"] = (
            w.lookup_action("wrap-mode") is not None
            and w.lookup_action("toggle-wrap") is not None
        )
        self.out["default_on"] = w._wrap_on()
        self.out["meta_default_1"] = w.store.get_meta("word_wrap", "1") == "1"
        self.out["page_default_word_char"] = (
            self.page.view.get_wrap_mode() == Gtk.WrapMode.WORD_CHAR
        )
        btn = getattr(w, "wrap_button", None)
        self.out["button_exists"] = btn is not None
        self.out["button_initial_active"] = btn is not None and btn.get_active()
        GLib.timeout_add(400, self.s1_turn_off)
        return False

    def s1_turn_off(self) -> bool:
        w = self.app.window
        _mark(f"s1 before state={w._wrap_on()} p1={int(self.page.view.get_wrap_mode())}")
        w.activate_action("win.toggle-wrap", None)
        self.out["off_state"] = not w._wrap_on()
        self.out["off_meta_0"] = w.store.get_meta("word_wrap", "1") == "0"
        self.out["off_page_mode_none"] = (
            self.page.view.get_wrap_mode() == Gtk.WrapMode.NONE
        )
        self.out["off_button_synced"] = not w.wrap_button.get_active()
        _mark(f"s1 after state={w._wrap_on()} p1={int(self.page.view.get_wrap_mode())}")
        GLib.timeout_add(200, self.s2_newtab_inherits_off)
        return False

    def s2_newtab_inherits_off(self) -> bool:
        w = self.app.window
        _mark(f"s2 enter state={w._wrap_on()} p1={int(self.page.view.get_wrap_mode())}")
        self.page2 = w.new_tab("txt")
        _mark(f"s2 newtab p2={int(self.page2.view.get_wrap_mode())}")
        self.out["newtab_mode_value"] = int(self.page2.view.get_wrap_mode())
        self.out["newtab_inherits_none"] = (
            self.page2.view.get_wrap_mode() == Gtk.WrapMode.NONE
        )
        GLib.timeout_add(400, self.s3_layout_off)
        return False

    def s3_layout_off(self) -> bool:
        if not self._layout_ready(self.page):
            GLib.timeout_add(200, self.s3_layout_off)
            return False
        h = self._heights(self.page)
        self.out["layout_off_heights"] = f"{h['normal']}/{h['token']}"
        self.out["layout_off_viewport_ready"] = h["viewport"] > 0
        # 关闭态：长串单行（不折）。NONE 下 GTK 对未验证行给估算行高，
        # 实测可能 < 普通行高，故判 ≤ 而非判等。
        self.out["layout_off_not_wrapped"] = h["token"] <= h["normal"]
        w = self.app.window
        _mark(f"s3 state={w._wrap_on()} p1={int(self.page.view.get_wrap_mode())}")
        GLib.timeout_add(200, self.s4_turn_on)
        return False

    def s4_turn_on(self) -> bool:
        w = self.app.window
        self.out["diag_s4_state_before"] = w._wrap_on()
        _mark(f"s4 enter state={w._wrap_on()} p1={int(self.page.view.get_wrap_mode())}")
        w.activate_action("win.toggle-wrap", None)
        self.out["on_state"] = w._wrap_on()
        self.out["on_meta_1"] = w.store.get_meta("word_wrap", "1") == "1"
        self.out["on_page_mode_word_char"] = (
            self.page.view.get_wrap_mode() == Gtk.WrapMode.WORD_CHAR
            and self.page2.view.get_wrap_mode() == Gtk.WrapMode.WORD_CHAR
        )
        self.out["on_button_synced"] = w.wrap_button.get_active()
        _mark(
            f"s4 after state={w._wrap_on()} "
            f"p1={int(self.page.view.get_wrap_mode())} "
            f"p2={int(self.page2.view.get_wrap_mode())}"
        )
        GLib.timeout_add(400, self.s5_layout_on)
        return False

    def s5_layout_on(self) -> bool:
        h = self._heights(self.page)
        self.out["layout_on_heights"] = f"{h['normal']}/{h['token']}"
        # 开启态：长串折成多行（纵向展开）
        self.out["layout_on_wrapped"] = h["token"] > h["normal"]
        w = self.app.window
        p3 = w.new_tab("txt")
        self.out["newtab_on_word_char"] = (
            p3.view.get_wrap_mode() == Gtk.WrapMode.WORD_CHAR
        )
        _mark(f"s5 newtab3={int(p3.view.get_wrap_mode())}")
        self.finish()
        return False


if __name__ == "__main__":
    WrapTest().run()
