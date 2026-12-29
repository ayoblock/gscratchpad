"""Goto Anything + 跳转行号端到端 GUI 测试（1.18.44）。

用法：/usr/bin/python3 tests/test_goto_gui.py
输出 JSON（ensure_ascii=False），全部断言键为 true 即通过。

覆盖真实动作路径（activate_action）：
1. win.goto-anything 弹框同时含笔记库文档 + 项目目录文件；
2. 输入模糊查询过滤候选，row-activated 信号打开笔记 / 本机文件；
3. 项目目录变更持久化到 meta；
4. win.goto-line 弹框定位光标行；
5. 标题栏 Markdown 工具栏 tooltip 不含「开关，第二行常驻显示」。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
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

from scratchpad import keymap  # noqa: E402
from scratchpad.application import ScratchpadApp  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-goto-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")
PROJ = TMP / "project"
PROJ.mkdir()
(PROJ / "README.md").write_text("# readme\n", encoding="utf-8")
(PROJ / "main.py").write_text("print('hello')\n", encoding="utf-8")
(PROJ / "sub").mkdir()
(PROJ / "sub" / "notes.md").write_text("# notes\n", encoding="utf-8")


class GotoGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict = {}
        self.note_id = None

    def s0_setup(self) -> bool:
        w = self.app.window
        doc = w.store.create_document("md", title="我的特殊笔记")
        self.note_id = doc.id
        w.add_tab(replace(doc, content="\n".join(f"行{i}" for i in range(1, 31))))
        w.store.set_meta("goto_project_dir", str(PROJ), wait=True)
        self.out["accel_p"] = "<Control>P" in keymap.ACCELS.get("win.goto-anything", [])
        self.out["accel_j"] = "<Control>J" in keymap.ACCELS.get("win.goto-line", [])
        self.out["tooltip_clean"] = "开关，第二行常驻显示" not in (
            w.md_toggle.get_tooltip_text() or ""
        )
        GLib.timeout_add(200, self.s1_open_goto)
        return False

    def s1_open_goto(self) -> bool:
        w = self.app.window
        w.activate_action("win.goto-anything", None)
        dlg = w._goto_dialog
        self.out["dialog_opened"] = dlg is not None
        labels = [i.label for i in dlg._items]
        self.out["has_note"] = "我的特殊笔记" in labels
        self.out["has_files"] = {"README.md", "main.py", "sub/notes.md"}.issubset(set(labels))
        dlg.entry.set_text("main")
        self.out["filter_works"] = [i.label for i in dlg._displayed] == ["main.py"]
        # 走真实 row-activated 信号打开项目文件
        row = dlg.listbox.get_row_at_index(0)
        dlg.listbox.emit("row-activated", row)
        GLib.timeout_add(400, self.s2_verify_file_opened)
        return False

    def s2_verify_file_opened(self) -> bool:
        w = self.app.window
        page = w._current_page()
        buf = page.buffer
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        self.out["file_opened"] = "print('hello')" in text
        # 再次打开 Goto，搜索笔记并激活
        w.activate_action("win.goto-anything", None)
        dlg = w._goto_dialog
        dlg.entry.set_text("特殊")
        self.out["note_filter_works"] = [i.label for i in dlg._displayed] == ["我的特殊笔记"]
        row = dlg.listbox.get_row_at_index(0)
        dlg.listbox.emit("row-activated", row)
        GLib.timeout_add(300, self.s3_verify_note_opened)
        return False

    def s3_verify_note_opened(self) -> bool:
        w = self.app.window
        page = w._current_page()
        self.out["note_opened"] = page.doc_id == self.note_id
        # 跳转行号：win.goto-line → 输入 25 → response ok
        w.activate_action("win.goto-line", None)
        dlg = w._goto_line_dialog
        self.out["goto_line_opened"] = dlg is not None
        entry = dlg.get_extra_child()
        entry.set_text("25")
        dlg.emit("response", "ok")
        cursor = page.buffer.get_iter_at_mark(page.buffer.get_insert())
        if isinstance(cursor, tuple):
            cursor = cursor[1]
        self.out["goto_line_applied"] = cursor.get_line() + 1 == 25
        # 项目目录持久化
        self.out["project_dir_persisted"] = (
            w.store.get_meta("goto_project_dir", "") == str(PROJ)
        )
        print(json.dumps(self.out, ensure_ascii=False, default=str), flush=True)
        w.close()
        self.app.quit()
        return False

    def run(self) -> None:
        GLib.timeout_add(1000, self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["gscratchpad-goto-test"])


if __name__ == "__main__":
    GotoGuiTest().run()
