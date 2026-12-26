"""独立文档对比窗口 GUI 冒烟测试（1.18.34）。

用法：/usr/bin/python3 tests/test_compare_gui.py <SCRATCHPAD_DATA_DIR>
独立数据目录，不碰真实用户数据。输出 JSON 并退出。

覆盖：
1. win.compare 打开独立窗口，不破坏 app.window 单实例；
2. 左侧笔记库下拉 + 右侧磁盘文件路径（真实信号路径）触发逐行差异；
3. 差异高亮 tag 存在、两侧行数对齐、只读属性；
4. 双向滚动联动（左→右、右→左）；
5. 关闭后主窗口与笔记内容不受影响。
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import replace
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

from gi.repository import Gio, GLib  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402

NOTE_TEXT = "".join(f"笔记第{i}行内容\n" for i in range(1, 121))
DISK_LINES = [f"笔记第{i}行内容" for i in range(1, 121)]
DISK_LINES[49] = "磁盘第50行已被修改"
DISK_TEXT = "\n".join(DISK_LINES + ["新增行A", "新增行B"]) + "\n"

out: dict = {}
printed = False


def emit() -> None:
    global printed
    if not printed:
        print(json.dumps(out, ensure_ascii=False), flush=True)
        printed = True


class Harness:
    def __init__(self, disk_path: Path) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.disk_path = disk_path

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    def setup(self) -> None:
        w = self.w()
        doc = w.store.create_document("md", title="对比测试笔记")
        self._doc_id = doc.id
        doc = replace(doc, content=NOTE_TEXT)
        w.store.submit_save(doc, wait=True)
        out["menu_has_compare"] = any(
            c.action == "win.compare"
            for s in w._menu_sections()
            for c in s.items
        )
        w.activate_action("win.compare", None)
        out["compare_window_opened"] = w._compare_window is not None
        out["single_window_kept"] = self.app.window is w
        cw = w._compare_window
        out["doc_dropdown_count"] = cw._doc_model.get_n_items()
        out["left_selected"] = cw._doc_dropdown.get_selected()
        cw._path_entry.set_text(str(self.disk_path))
        cw._path_entry.emit("activate")
        r = cw._result
        out["diff_added"] = r.added
        out["diff_removed"] = r.removed
        out["diff_replaced"] = r.replaced
        out["rows_aligned"] = len(r.left) == len(r.right)
        out["left_textview_tag_delete"] = cw.left_view.get_buffer().get_tag_table().lookup("delete") is not None
        out["right_textview_tag_insert"] = cw.right_view.get_buffer().get_tag_table().lookup("insert") is not None
        out["readonly"] = (
            not cw.left_view.get_editable()
            and not cw.right_view.get_editable()
            and not cw.left_view.get_cursor_visible()
            and not cw.right_view.get_cursor_visible()
        )
        out["subtitle"] = cw._title.get_subtitle()
        self.at(0.5, self.scroll_left_to_right)

    def scroll_left_to_right(self) -> None:
        cw = self.w()._compare_window
        span = cw.left_adj.get_upper() - cw.left_adj.get_page_size()
        out["left_span"] = span
        cw.left_adj.set_value(span * 0.5)
        self.at(0.4, self.verify_left_to_right)

    def verify_left_to_right(self) -> None:
        cw = self.w()._compare_window
        span_l = cw.left_adj.get_upper() - cw.left_adj.get_page_size()
        span_r = cw.right_adj.get_upper() - cw.right_adj.get_page_size()
        frac_l = cw.left_adj.get_value() / span_l if span_l > 0 else 0.0
        frac_r = cw.right_adj.get_value() / span_r if span_r > 0 else 0.0
        out["l2r_frac_left"] = round(frac_l, 3)
        out["l2r_frac_right"] = round(frac_r, 3)
        out["l2r_linked"] = abs(frac_l - frac_r) < 0.02
        cw.right_adj.set_value(span_r * 0.9)
        self.at(0.4, self.verify_right_to_left)

    def verify_right_to_left(self) -> None:
        cw = self.w()._compare_window
        span_l = cw.left_adj.get_upper() - cw.left_adj.get_page_size()
        span_r = cw.right_adj.get_upper() - cw.right_adj.get_page_size()
        frac_l = cw.left_adj.get_value() / span_l if span_l > 0 else 0.0
        frac_r = cw.right_adj.get_value() / span_r if span_r > 0 else 0.0
        out["r2l_frac_left"] = round(frac_l, 3)
        out["r2l_frac_right"] = round(frac_r, 3)
        out["r2l_linked"] = abs(frac_l - frac_r) < 0.02
        cw.close()
        self.at(0.4, self.finish)

    def finish(self) -> None:
        w = self.w()
        doc = w.store.get(self._doc_id)
        out["compare_ref_cleared"] = w._compare_window is None
        out["main_window_alive"] = w.get_visible()
        out["note_unchanged"] = doc is not None and doc.content == NOTE_TEXT
        emit()
        w.close()
        self.app.quit()


def main() -> int:
    data_dir = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SCRATCHPAD_DATA_DIR")
    if not data_dir:
        print("用法：test_compare_gui.py <data_dir>", file=sys.stderr)
        return 2
    os.environ["XDG_DATA_HOME"] = data_dir
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    disk_path = Path(data_dir) / "disk_compare.md"
    disk_path.write_text(DISK_TEXT, encoding="utf-8")

    h = Harness(disk_path)
    h.at(1.0, h.setup)
    h.at(20.0, lambda: (out.setdefault("timeout", True), h.finish()))
    h.app.run(["compare-gui-test"])
    emit()
    ok = all([
        out.get("menu_has_compare"),
        out.get("compare_window_opened"),
        out.get("single_window_kept"),
        out.get("doc_dropdown_count", 0) >= 1,
        out.get("diff_added") == 3,
        out.get("diff_removed") == 1,
        out.get("diff_replaced") == 1,
        out.get("rows_aligned"),
        out.get("left_textview_tag_delete"),
        out.get("right_textview_tag_insert"),
        out.get("readonly"),
        "新增 3 行" in (out.get("subtitle") or ""),
        (out.get("left_span") or 0) > 0,
        out.get("l2r_linked"),
        out.get("r2l_linked"),
        out.get("compare_ref_cleared"),
        out.get("main_window_alive"),
        out.get("note_unchanged"),
        "error" not in json.dumps(out),
    ])
    print("RESULT:", "PASS" if ok else "FAIL", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
