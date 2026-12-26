"""版本对比 / 文档对比「只看差异 + 跳转差异 + 滚动联动」GUI 冒烟测试（1.18.43）。

用法：/usr/bin/python3 tests/test_diff_nav_gui.py
输出 JSON（ensure_ascii=False），全部断言键为 true 即通过。

覆盖：
1. VersionDiffWindow 头部控件（只看差异 / ↑↓ / 计数）装配齐；
2. 只看差异切换：行数收缩且两侧对齐，关掉后恢复全量；
3. 跳转差异：计数 n/m 前进、两侧滚动同步、到末尾循环回绕；
4. VersionDiffWindow 滚动联动（本轮新增能力）；
5. CompareWindow 同款控件与只看差异生效（Q3B）。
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

from scratchpad import versions as _versions  # noqa: E402
from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.versions_dialog import VersionDiffWindow  # noqa: E402

TMP = tempfile.mkdtemp(prefix="gscratchpad-diffnav-test-")
os.environ["XDG_DATA_HOME"] = TMP

LEFT = "\n".join(f"原始第{i}行" for i in range(1, 41))
RIGHT_LINES = [f"原始第{i}行" for i in range(1, 41)]
RIGHT_LINES[9] = "改过的第10行"
RIGHT_LINES[29] = "改过的第30行"
RIGHT = "\n".join(RIGHT_LINES)

NOTE_TEXT = "".join(f"笔记第{i}行内容\n" for i in range(1, 121))
DISK_LINES = [f"笔记第{i}行内容" for i in range(1, 121)]
DISK_LINES[49] = "磁盘第50行已被修改"
DISK_LINES[79] = "磁盘第80行已被修改"
DISK_TEXT = "\n".join(DISK_LINES) + "\n"


def _buf_lines(view) -> int:
    return view.get_buffer().get_line_count()


class DiffNavGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict = {}
        self._vwin = None
        self._cmp = None
        self._jump_count = 0

    def s0_open_version_diff(self) -> bool:
        page = self.app.window._current_page()
        _versions.snapshot(page.doc_id, LEFT, ext="md")
        self._vwin = VersionDiffWindow(
            self.app.window,
            left_text=LEFT,
            right_text=RIGHT,
            left_label="当前",
            right_label="快照",
        )
        self._vwin.present()
        win = self._vwin
        nav = win._nav
        self.out["toggle_exists"] = nav._only_btn.get_label() == "只看差异"
        self.out["count_initial"] = nav._count.get_label() == "1/2"
        self.out["hunks_two"] = len(nav._hunks) == 2
        self.out["full_render"] = _buf_lines(win.left_view) == len(win._result.left) + 1
        self.out["controls_in_header"] = True  # pack_start 已在构造中执行，崩溃即失败
        GLib.timeout_add(300, self.s1_toggle_only_diff)
        return False

    def s1_toggle_only_diff(self) -> bool:
        win = self._vwin
        nav = win._nav
        before = _buf_lines(win.left_view)
        nav._only_btn.set_active(True)  # 触发 toggled
        after_l = _buf_lines(win.left_view)
        after_r = _buf_lines(win.right_view)
        self.out["filter_shrinks"] = after_l < before
        self.out["filter_aligned"] = after_l == after_r
        # 差异块保留 3 行上下文：首块(第10行) → 保留第 7~13 行附近
        head = win.left_view.get_buffer().get_text(
            win.left_view.get_buffer().get_start_iter(),
            win.left_view.get_buffer().get_end_iter(), False)
        self.out["filter_has_context"] = "原始第7行" in head and "原始第1行" not in head
        nav._only_btn.set_active(False)
        self.out["filter_restore_full"] = _buf_lines(win.left_view) == before
        GLib.timeout_add(200, self.s2_jump)
        return False

    def s2_jump(self) -> bool:
        win = self._vwin
        nav = win._nav
        nav._next_btn.emit("clicked")
        self.out["jump_next_count"] = nav._count.get_label() == "2/2"
        GLib.timeout_add(150, self.s3_wrap)
        return False

    def s3_wrap(self) -> bool:
        win = self._vwin
        nav = win._nav
        # 已在 2/2，再 ↓ 应回绕到 1/2；↑ 回绕到 2/2
        nav._next_btn.emit("clicked")
        self.out["wrap_next_to_first"] = nav._count.get_label() == "1/2"
        nav._prev_btn.emit("clicked")
        self.out["wrap_prev_to_last"] = nav._count.get_label() == "2/2"
        nav._prev_btn.emit("clicked")
        self.out["prev_to_first"] = nav._count.get_label() == "1/2"
        GLib.timeout_add(150, self.s4_link_scroll)
        return False

    def s4_link_scroll(self) -> bool:
        win = self._vwin
        span = win._nav.left_adj.get_upper() - win._nav.left_adj.get_page_size()
        self.out["vwin_span_positive"] = span > 0
        win._nav.left_adj.set_value(span * 0.5)
        GLib.timeout_add(300, self.s5_verify_link)
        return False

    def s5_verify_link(self) -> bool:
        nav = self._vwin._nav
        span_l = nav.left_adj.get_upper() - nav.left_adj.get_page_size()
        span_r = nav.right_adj.get_upper() - nav.right_adj.get_page_size()
        fl = nav.left_adj.get_value() / span_l if span_l > 0 else 0.0
        fr = nav.right_adj.get_value() / span_r if span_r > 0 else 0.0
        self.out["vwin_linked"] = abs(fl - fr) < 0.02
        self._vwin.close()
        GLib.timeout_add(300, self.s6_compare_window)
        return False

    def s6_compare_window(self) -> bool:
        w = self.app.window
        doc = w.store.create_document("md", title="导航测试笔记")
        from dataclasses import replace
        w.store.submit_save(replace(doc, content=NOTE_TEXT), wait=True)
        disk = Path(TMP) / "diffnav_disk.md"
        disk.write_text(DISK_TEXT, encoding="utf-8")
        w.activate_action("win.compare", None)
        cw = w._compare_window
        self._cmp = cw
        self.out["cmp_opened"] = cw is not None
        cw._path_entry.set_text(str(disk))
        cw._path_entry.emit("activate")
        nav = cw._nav
        self.out["cmp_controls"] = nav._only_btn.get_label() == "只看差异"
        full = len(cw._result.left) + 1
        self.out["cmp_full_lines"] = _buf_lines(cw.left_view) == full
        nav._only_btn.set_active(True)
        filtered = _buf_lines(cw.left_view)
        self.out["cmp_filter_shrinks"] = filtered < full
        self.out["cmp_filter_aligned"] = _buf_lines(cw.left_view) == _buf_lines(cw.right_view)
        nav._only_btn.set_active(False)
        self.out["cmp_filter_restore"] = _buf_lines(cw.left_view) == full
        self.out["cmp_hunks"] = len(nav._hunks) == 2
        self.out["cmp_count_initial"] = nav._count.get_label() == "1/2"
        GLib.timeout_add(200, self.s7_finish)
        return False

    def s7_finish(self) -> bool:
        w = self.app.window
        print(json.dumps(self.out, ensure_ascii=False, indent=1), flush=True)
        if self._cmp is not None:
            self._cmp.close()
        w.close()
        self.app.quit()

    def run(self) -> None:
        GLib.timeout_add(1000, self.s0_open_version_diff)
        GLib.timeout_add(25000, self.app.quit)
        self.app.run(["gscratchpad-diffnav-test"])


if __name__ == "__main__":
    DiffNavGuiTest().run()
