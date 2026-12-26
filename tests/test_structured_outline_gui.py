"""结构化格式大纲 GUI 冒烟测试（1.18.37）。

用法：/usr/bin/python3 tests/test_structured_outline_gui.py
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

TMP = tempfile.mkdtemp(prefix="gscratchpad-outline-test-")
os.environ["XDG_DATA_HOME"] = TMP

CASES = (
    ("xml", "<root>\n  <a>\n    <b>x</b>\n  </a>\n</root>\n", 3),
    ("kml", "<kml><Document><name>地图</name><Placemark><name>北京</name></Placemark></Document></kml>", 2),
    ("json", '{\n  "a": {\n    "b": 1\n  }\n}\n', 2),
    ("py", "class A:\n    def m(self):\n        pass\n", 2),
    ("sh", "function f() {\n  echo hi\n}\n", 1),
)


def _outline_rows(listbox) -> int:
    count = 0
    ch = listbox.get_first_child()
    while ch is not None:
        if type(ch).__name__ == "OutlineRow":
            count += 1
        ch = ch.get_next_sibling()
    return count


class StructuredOutlineGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict = {}

    def s0(self) -> None:
        w = self.app.window
        for fmt, text, expect in CASES:
            p = w.new_tab(fmt)
            p.buffer.set_text(text)
            w._refresh_outline_now()
            self.out[f"{fmt}_headings"] = len(w._outline_headings) == expect
            self.out[f"{fmt}_sidebar"] = _outline_rows(w.sidebar.outline_list) == expect
            self.out[f"{fmt}_inline"] = (
                p.outline_panel is not None
                and _outline_rows(p.outline_panel.outline_list) == expect
            )
            self.out[f"{fmt}_hint"] = "当前格式暂无可识别的结构标题" not in w.sidebar.outline_hint.get_text()
            # 源码模式大纲点击跳到精确行
            w.set_mode("source")
            target = w._outline_headings[-1]
            w.goto_outline_heading(target)
            line = p.buffer.get_iter_at_mark(p.buffer.get_insert()).get_line() + 1
            self.out[f"{fmt}_goto_line"] = line == target.line
            # 纯预览模式点击大纲不报错（代码类走按行号比例）
            w.set_mode("preview")
            try:
                w.goto_outline_heading(target)
                self.out[f"{fmt}_preview_goto"] = True
            except Exception as exc:  # noqa: BLE001
                self.out[f"{fmt}_preview_goto"] = str(exc)
            # 分屏同步锚点表仍只用于 md/html，避免破坏既有同步
            w.set_mode("split")
            p._sync_rebuild_headings()
            self.out[f"{fmt}_sync_headings_empty"] = p._sync_headings == []

        # 无结构格式仍显示占位提示，不崩溃
        p_txt = w.new_tab("txt")
        p_txt.buffer.set_text("普通文本\n")
        w._refresh_outline_now()
        self.out["txt_placeholder"] = (
            len(w._outline_headings) == 0
            and "当前格式暂无可识别的结构标题" in w.sidebar.outline_hint.get_text()
        )
        print(json.dumps(self.out, ensure_ascii=False, indent=1), flush=True)
        self.app.quit()

    def run(self) -> None:
        GLib.idle_add(self.s0)
        GLib.timeout_add(20000, self.app.quit)
        self.app.run(["gscratchpad-outline-test"])


if __name__ == "__main__":
    StructuredOutlineGuiTest().run()
