"""1.18.52 端到端 GUI 测试：批注并入页内大纲栏双页签 + 右上角文档批注入口 Ctrl+F8。

用法：/usr/bin/python3 tests/test_v1852_gui.py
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

from gi.repository import Gio, GLib, Gtk  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad import keymap  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-1852-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")


class V1852Test:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0)
        GLib.timeout_add(20000, self.app.quit)
        self.app.run(["v1852-test"])

    def finish(self) -> None:
        self.app.window.close()
        print(json.dumps(self.out, ensure_ascii=False), flush=True)

    def at(self, ms: int, func) -> None:
        GLib.timeout_add(ms, lambda: (func(), False)[1])

    def s0(self) -> None:
        w = self.app.window
        t = TMP / "s.py"
        t.write_text("def f():\n    return 1\n\nprint('hi')\n", encoding="utf-8")
        w.open_file_paths([str(t)])
        self.at(400, self.s1)

    def s1(self) -> None:
        w = self.app.window
        page = w._current_page()
        panel = page.outline_panel
        ap = panel.annotations_panel

        # 提示词：文档大纲删去「页内大纲栏」，文档批注仅名称与快捷键
        self.out["outline_tooltip"] = w.outline_toggle.get_tooltip_text()
        self.out["annotation_tooltip"] = w.annotation_toggle.get_tooltip_text()
        self.out["outline_tooltip_clean"] = (
            w.outline_toggle.get_tooltip_text() == "文档大纲（F8）"
        )
        self.out["annotation_tooltip_exact"] = (
            w.annotation_toggle.get_tooltip_text() == "文档批注（Ctrl+F8）"
        )
        self.out["both_header_toggles"] = (
            isinstance(w.outline_toggle, Gtk.ToggleButton)
            and isinstance(w.annotation_toggle, Gtk.ToggleButton)
        )
        # 批注图标位于大纲图标右侧
        ok1, b1 = Gtk.Widget.compute_bounds(w.outline_toggle, w._header)
        ok2, b2 = Gtk.Widget.compute_bounds(w.annotation_toggle, w._header)
        self.out["annotation_right_of_outline"] = (
            b2.get_x() > b1.get_x() if (ok1 and ok2) else False
        )
        # 快捷键与动作
        self.out["accel_ctrl_f8"] = keymap.ACCELS.get("win.toggle-annotations") == ["<Control>F8"]
        self.out["action_exists"] = w.lookup_action("toggle-annotations") is not None

        # 双页签初始态为大纲
        self.out["initial_tab_outline"] = panel.stack.get_visible_child_name() == "outline"

        # Ctrl+F8 → 切到批注页并展开栏
        w.activate_action("win.toggle-annotations")
        self.out["ctrl_f8_to_annotations"] = panel.stack.get_visible_child_name() == "annotations"
        self.out["annotation_toggle_active"] = w.annotation_toggle.get_active()
        self.out["bar_visible"] = page.outline_visible()
        self.out["tab_persisted_annotations"] = w.store.get_meta("inline_panel_tab") == "annotations"

        # 内嵌输入行添加批注
        ap.entry.set_text("检查输出")
        ap._on_add_clicked(None)
        anns = w._annotations_of(page)
        self.out["add_via_inline_entry"] = (
            len(anns) == 1 and anns[0].text == "检查输出" and ap.entry.get_text() == ""
        )
        self.out["list_renders_row"] = ap.listbox.get_first_child() is not None
        # 1.18.53：移除「图标 + 批注」标题行，输入区改下划线 + 纸飞机发送按钮
        self.out["title_row_removed"] = not hasattr(ap, "count_label")
        self.out["entry_underline_style"] = "annotation-entry" in ap.entry.get_css_classes()
        self.out["send_icon_style"] = (
            ap.send_btn.get_icon_name() == "send-to-symbolic"
            and "annotation-send" in ap.send_btn.get_css_classes()
        )

        # 命令入口仍走页内栏
        w.activate_action("win.annotations")
        self.out["cmd_stays_on_annotations"] = panel.stack.get_visible_child_name() == "annotations"
        w.activate_action("win.annotation-add")
        self.out["add_cmd_stays_on_annotations"] = panel.stack.get_visible_child_name() == "annotations"

        # 删除
        w._on_annotation_delete(page, anns[0].id)
        self.out["deleted"] = len(w._annotations_of(page)) == 0

        # Ctrl+F8 切回大纲
        w.activate_action("win.toggle-annotations")
        self.out["ctrl_f8_back_outline"] = panel.stack.get_visible_child_name() == "outline"
        self.out["annotation_toggle_off"] = not w.annotation_toggle.get_active()

        # 页内大纲列表仍完整
        self.out["outline_list_intact"] = panel.outline_list.get_first_child() is not None

        # 1.18.53：命令菜单「文档」分组移除「保存编码：…」「换行符：…」共 6 项，
        # 但右键「编码与换行」与动作仍保留
        doc_sec = [s for s in w._menu_sections() if s.title == "文档"][0]
        self.out["doc_menu_no_encoding_items"] = not any(
            c.label.startswith(("保存编码：", "换行符：")) for c in doc_sec.items
        )
        self.out["encoding_actions_kept"] = (
            w.lookup_action("doc-encoding") is not None
            and w.lookup_action("doc-line-ending") is not None
        )

        self.finish()


if __name__ == "__main__":
    V1852Test().run()
