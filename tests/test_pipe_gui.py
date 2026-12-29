"""管道外部命令端到端 GUI 测试（1.18.44）。

用法：/usr/bin/python3 tests/test_pipe_gui.py
输出 JSON（ensure_ascii=False），全部断言键为 true 即通过。

覆盖真实动作路径（activate_action("win.pipe") → Adw.AlertDialog response）：
1. 有选区：只有选中片段经 sort -u 处理，其余正文零扰动；
2. 无选区：整篇经 sort 处理（Q3A）；
3. 命令历史持久化到 meta；
4. 失败命令（非零退出码）不写回正文。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from dataclasses import replace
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

from gi.repository import Gio, GLib  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-pipe-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")


class PipeGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict = {}
        self.page = None

    @staticmethod
    def _text(page) -> str:
        b = page.buffer
        return b.get_text(b.get_start_iter(), b.get_end_iter(), False)

    @staticmethod
    def _select(page, a: int, b: int) -> None:
        page.buffer.select_range(
            page.buffer.get_iter_at_offset(a), page.buffer.get_iter_at_offset(b)
        )

    def _invoke(self, cmd: str, then, key: str, *, expect_change: bool = True) -> None:
        """走 win.pipe 弹出真实对话框，填入 cmd 并触发 ok 响应，轮询等待异步完成。"""
        w = self.app.window
        w.activate_action("win.pipe", None)
        dlg = w._pipe_dialog
        if dlg is None:
            self.out[key] = "对话框未打开"
            self.finish()
            return
        extra = dlg.get_extra_child()
        entry = extra.get_first_child()
        entry.set_text(cmd)
        before = self._text(self.page)
        dlg.emit("response", "ok")
        deadline = time.monotonic() + 10.0

        def tick() -> bool:
            changed = self._text(self.page) != before
            if (changed if expect_change else True) or time.monotonic() > deadline:
                then()
                return False
            return True

        GLib.timeout_add(25, tick)

    def finish(self) -> None:
        print(json.dumps(self.out, ensure_ascii=False, default=str), flush=True)
        self.app.quit()

    def s0_setup(self) -> bool:
        w = self.app.window
        doc = w.store.create_document("txt")
        self.page = w.add_tab(replace(doc, content="head\nb\na\nb\ntail"))
        w.tabview.set_selected_page(self.page.tab)
        self.out["action_exists"] = w.lookup_action("pipe") is not None
        # 选中 "b\na\nb"（偏移 5..10）
        self._select(self.page, 5, 10)
        self._invoke("sort -u", self.s1_verify_selection, "selection_result_unchanged")
        return False

    def s1_verify_selection(self) -> bool:
        got = self._text(self.page)
        self.out["selection_result"] = got == "head\na\nb\ntail"
        self.out["history_saved"] = "sort -u" in (
            self.app.window.store.get_meta("pipe_history", "") or ""
        )
        # 无选区 → 整篇排序（Q3A）
        self._select(self.page, 0, 0)
        self._invoke("sort", self.s2_verify_whole, "whole_result_unchanged")
        return False

    def s2_verify_whole(self) -> bool:
        got = self._text(self.page)
        self.out["whole_result"] = got == "a\nb\nhead\ntail"
        # 失败命令：非零退出码，正文保持不变
        before = got
        self._invoke(
            "exit 9",
            lambda: self.s3_verify_error(before),
            "error_result_unchanged",
            expect_change=False,
        )
        return False

    def s3_verify_error(self, before: str) -> None:
        self.out["error_no_writeback"] = self._text(self.page) == before
        self.finish()

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(60000, self.app.quit)
        self.app.run(["gscratchpad-pipe-test"])


if __name__ == "__main__":
    PipeGuiTest().run()
