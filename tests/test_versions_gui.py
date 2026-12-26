"""版本历史（快照 / 对比 / 恢复）+ 预览块工具条 GUI 冒烟测试。

用法：/usr/bin/python3 tests/test_versions_gui.py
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

from scratchpad import versions as _versions  # noqa: E402
from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.preview import PreviewPane  # noqa: E402
from scratchpad.versions_dialog import VersionDiffWindow, VersionsDialog  # noqa: E402

TMP = tempfile.mkdtemp(prefix="gscratchpad-versions-test-")
os.environ["XDG_DATA_HOME"] = TMP


class VersionsGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict = {}

    def s0_snapshot_and_menu(self) -> None:
        w = self.app.window
        page = w._current_page()
        # 菜单入口
        secs = w._menu_sections()
        tool = [s for s in secs if s.title == "工具"][0]
        self.out["menu_has_versions"] = any(
            c.action == "win.versions" for c in tool.items
        )
        # 模拟两次手动保存快照（内容不同）
        _versions.snapshot(page.doc_id, "# v1\n第一版内容\n", ext="md")
        _versions.snapshot(page.doc_id, "# v2\n第二版内容\n", ext="md")
        self.out["snapshots_listed"] = len(_versions.list_versions(page.doc_id)) == 2
        GLib.idle_add(self.s1_open_dialog)

    def s1_open_dialog(self) -> bool:
        w = self.app.window
        w.open_versions_history()
        dlg = w._versions_dialog
        self.out["dialog_type"] = type(dlg).__name__ == "VersionsDialog"
        rows = []
        ch = dlg.listbox.get_first_child()
        while ch is not None:
            rows.append(type(ch).__name__)
            ch = ch.get_next_sibling()
        self.out["rows_two"] = len(rows) == 2
        GLib.timeout_add(300, self.s2_compare)
        return False

    def s2_compare(self) -> bool:
        w = self.app.window
        items = _versions.list_versions(w._current_page().doc_id)
        w._on_version_compare(items[0].path)
        page = w._current_page()
        win = VersionDiffWindow(
            w,
            left_text=page.snapshot_text(),
            right_text=_versions.read_version(items[0].path),
            left_label="当前", right_label="快照",
        )
        self.out["diff_window_type"] = type(win).__name__ == "VersionDiffWindow"
        lt = win.left_view.get_buffer().get_text(
            win.left_view.get_buffer().get_start_iter(),
            win.left_view.get_buffer().get_end_iter(), False)
        rt = win.right_view.get_buffer().get_text(
            win.right_view.get_buffer().get_start_iter(),
            win.right_view.get_buffer().get_end_iter(), False)
        self.out["diff_left_current"] = page.snapshot_text() in lt
        self.out["diff_right_snapshot"] = "# v2" in rt
        win.close()
        GLib.timeout_add(200, self.s3_restore, items[1].path)
        return False

    def s3_restore(self, path) -> bool:
        w = self.app.window
        page = w._current_page()
        before = page.snapshot_text()
        w._on_version_restore(path, _versions.read_version(path))
        after = page.snapshot_text()
        self.out["restore_applied"] = after == "# v1\n第一版内容\n"
        self.out["restore_before_snapped"] = len(
            _versions.list_versions(page.doc_id)
        ) == 3  # 2 份 + 恢复前 1 份
        self.out["restore_saved_to_store"] = any(
            d.id == page.doc_id and d.content == after
            for d in w.store.all_documents()
        )
        self.out["dialog_refreshed"] = w._versions_dialog is not None
        GLib.timeout_add(200, self.s4_block_tools)
        return False

    def s4_block_tools(self) -> bool:
        # 预览块工具条：脚本 / 样式 / 消息通道装配齐
        self.out["js_has_wrap_toggle"] = "pre-wrap" in PreviewPane._BLOCK_TOOLBAR_JS
        self.out["js_skips_mermaid"] = "/mermaid/.test" in PreviewPane._BLOCK_TOOLBAR_JS
        self.out["js_quote_copy_only"] = "querySelectorAll('blockquote')" in PreviewPane._BLOCK_TOOLBAR_JS
        # 1.18.40：工具条改为文档流内块上方按钮排（悬浮式会遮挡代码/引用内容）
        self.out["bar_in_flow"] = (
            "position:absolute" not in PreviewPane._BLOCK_TOOLBAR_CSS
            and "display:flex" in PreviewPane._BLOCK_TOOLBAR_CSS
        )
        self.out["bar_above_block"] = (
            "w.appendChild(bar);w.appendChild(el);" in PreviewPane._BLOCK_TOOLBAR_JS
        )
        self.out["css_vars_follow_theme"] = "var(--fg)" in PreviewPane._BLOCK_TOOLBAR_CSS
        src = PreviewPane._ensure_view.__doc__ or ""
        self.out["handler_registered"] = "blockcopy" in (
            _source_of(PreviewPane._ensure_view)
        )
        _ = src
        print(json.dumps(self.out, ensure_ascii=False, indent=1), flush=True)
        self.app.quit()
        return False

    def run(self) -> None:
        GLib.idle_add(self.s0_snapshot_and_menu)
        GLib.timeout_add(20000, self.app.quit)
        self.app.run(["gscratchpad-versions-test"])


def _iter_descendants(node):  # pragma: no cover - 兼容旧探针写法
    ch = node.get_first_child()
    while ch is not None:
        yield ch
        yield from _iter_descendants(ch)
        ch = ch.get_next_sibling()


def _source_of(func) -> str:
    import inspect

    return inspect.getsource(func)


if __name__ == "__main__":
    VersionsGuiTest().run()
