"""1.18.50 四项端到端 GUI 测试：默认打开模式 / 注释切换 / 自用批注 / HEX 启动。

用法：/usr/bin/python3 tests/test_v1850_gui.py
输出 JSON（ensure_ascii=False），全部断言 true 即通过。独立 XDG_DATA_HOME。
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
from scratchpad import annotations as ann_mod  # noqa: E402
from scratchpad.editor import MODE_PREVIEW, MODE_SOURCE, MODE_SPLIT  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-1850-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")


class V1850Test:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["v1850-test"])

    def finish(self) -> None:
        self.app.window.close()
        print(json.dumps(self.out, ensure_ascii=False), flush=True)

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    def _fire(self, action: str, target: str | None = None) -> None:
        variant = GLib.Variant.new_string(target) if target is not None else None
        self.app.window.activate_action(f"win.{action}", variant)

    @staticmethod
    def _text(page) -> str:
        b = page.buffer
        return b.get_text(b.get_start_iter(), b.get_end_iter(), False)

    def s0_setup(self) -> None:
        w = self.w()
        self.page = w._current_page()
        self.target = TMP / "sample.py"
        self.target.write_text("def f():\n    return 1\n\nprint('hi')\n", encoding="utf-8")
        w.open_file_paths([str(self.target)])
        self.at(0.4, self.s1_default_open_mode)

    def s1_default_open_mode(self) -> None:
        w = self.w()
        # 设置默认打开模式为 split → 当前标签与 action/mode 全部切换
        w.set_default_open_mode(MODE_SPLIT)
        self.out["default_mode_split_current_page"] = w._current_page().mode == MODE_SPLIT
        self.out["default_mode_meta"] = w.store.get_meta("default_open_mode") == MODE_SPLIT
        self.out["default_mode_action"] = w.lookup_action("view-mode").get_state().get_string() == MODE_SPLIT
        self.out["default_mode_setting_exists"] = any(
            getattr(item, "key", "") == "default_open_mode"
            for col in w._settings_columns() for item in col.items
        )
        # 新打开一个文档，应采用默认 split
        other = TMP / "other.py"
        other.write_text("x = 1\n", encoding="utf-8")
        w.open_file_paths([str(other)])
        self.out["new_doc_uses_default_split"] = w._current_page().mode == MODE_SPLIT
        # 回退到 source，继续后续测试
        w.set_default_open_mode(MODE_SOURCE)
        # 切回 sample.py（open_file_paths 对已打开路径会激活既有标签）
        w.open_file_paths([str(self.target)])
        self.at(0.4, self.s2_comment_toggle)

    def s2_comment_toggle(self) -> None:
        page = self.w()._current_page()
        buf = page.buffer
        self.out["s2_is_sample"] = page.title == "sample"
        # 选中前两行
        it1 = buf.get_iter_at_line(0)[1]
        it2 = buf.get_iter_at_line(2)[1]
        it2.backward_char()
        buf.select_range(it1, it2)
        self._fire("comment-toggle")
        txt = self._text(page)
        self.out["comment_added"] = txt.startswith("# def f():\n    # return 1\n")
        self._fire("comment-toggle")
        txt2 = self._text(page)
        self.out["comment_removed"] = txt2 == "def f():\n    return 1\n\nprint('hi')\n"
        self.at(0.2, self.s3_annotations)

    def s3_annotations(self) -> None:
        w = self.w()
        page = w._current_page()
        buf = page.buffer
        buf.place_cursor(buf.get_iter_at_line(2)[1])
        # 走真实弹框路径（1.18.51 修复：GTK4 TextView 无 placeholder + Adw.Dialog 用 closed 信号）
        w.activate_action("win.annotation-add")
        dlg = w._annotations_dialog
        if dlg is not None:
            self.out["annotation_dialog_opened"] = True
            dlg._entry.get_buffer().set_text("检查输出")
            dlg._on_add_clicked(None)
        else:
            self.out["annotation_dialog_opened"] = False
        anns = w._annotations_of(page)
        self.out["annotation_added"] = len(anns) == 1 and anns[0].text == "检查输出"
        self.out["annotation_meta_persisted"] = bool(w.store.get_meta(ann_mod.META_KEY))
        w.activate_action("win.annotations")  # 查看批注：复用同一弹框刷新
        self.out["annotation_view_reuses_dialog"] = w._annotations_dialog is dlg
        w._on_annotation_jump(page, 0)  # 第 0 行有内容，跳转并选中整行
        self.out["annotation_jump_selects_line"] = buf.get_has_selection()
        if anns:
            w._on_annotation_delete(page, anns[0].id)
        self.out["annotation_deleted"] = len(w._annotations_of(page)) == 0
        self.at(0.2, self.s4_actions)

    def s4_actions(self) -> None:
        w = self.w()
        for action in ("comment-toggle", "annotations", "annotation-add", "hex-open"):
            self.out[f"action_{action}"] = w.lookup_action(action) is not None
        # 命令菜单含三条新命令
        labels = [c.label for s in w._menu_sections() for c in s.items]
        self.out["cmd_comment"] = any("注释 / 取消注释" == x for x in labels)
        self.out["cmd_annotations"] = any("查看批注…" == x for x in labels)
        self.out["cmd_hex"] = any("HEX编辑器" == x for x in labels)
        self.finish()


if __name__ == "__main__":
    V1850Test().run()
