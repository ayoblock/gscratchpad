"""设置「编辑与滚动 → 代码块自动换行」GUI 冒烟测试（1.18.43）。

用法：/usr/bin/python3 tests/test_codeblock_wrap_gui.py
输出 JSON（ensure_ascii=False），全部断言键为 true 即通过。

覆盖：
1. 设置行存在于「编辑与滚动」分组，getter/setter 接线；
2. set_code_block_wrap 持久化 meta 并应用到所有标签页预览；
3. 新建标签页自动套用全局状态；
4. 预览 JS 具备默认折行态钩子（window.__gsCodeWrap）与即时生效通道。
"""

from __future__ import annotations

import inspect
import json
import os
import sys
import tempfile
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
gi.require_version("GtkSource", "5")
gi.require_version("WebKit", "6.0")

from gi.repository import Gio, GLib  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.preview import PreviewPane  # noqa: E402

TMP = tempfile.mkdtemp(prefix="gscratchpad-codewrap-test-")
os.environ["XDG_DATA_HOME"] = TMP

CODE_TEXT = "# 测试\n\n```python\nprint('hello')\n```\n"


class CodeWrapGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict = {}

    def s0_default(self) -> bool:
        w = self.app.window
        self.out["default_off"] = w._code_block_wrap is False
        GLib.timeout_add(200, self.s1_turn_on)
        return False

    def s1_turn_on(self) -> bool:
        w = self.app.window
        page = w._current_page()
        # 懒加载：先强制创建 WebView，再开开关，验证换脚本 + 即时生效通道
        page.preview._ensure_view()
        w.set_code_block_wrap(True)
        self.out["attr_on"] = w._code_block_wrap is True
        self.out["meta_persisted"] = (w.store.get_meta("code_block_wrap", "0") or "0") == "1"
        self.out["page_applied"] = page.preview._code_block_wrap is True
        self.out["page_script_registered"] = page.preview._code_wrap_script is not None
        GLib.timeout_add(200, self.s2_new_tab)
        return False

    def s2_new_tab(self) -> bool:
        w = self.app.window
        doc = w.store.create_document("md", title="换行设置测试")
        w.add_tab(replace(doc, content=CODE_TEXT))
        page = w._pages.get(doc.id)
        self.out["new_tab_applied"] = (
            page is not None and page.preview._code_block_wrap is True
        )
        self.out["new_tab_page_is_current"] = w._current_page() is page
        GLib.timeout_add(200, self.s3_source_checks)
        return False

    def s3_source_checks(self) -> bool:
        w = self.app.window
        win_src = inspect.getsource(type(w))
        self.out["settings_row_exists"] = (
            '"code_block_wrap", "代码块自动换行"' in win_src
        )
        self.out["row_in_edit_group"] = (
            win_src.index("编辑与滚动") < win_src.index('"code_block_wrap"')
        )
        self.out["js_default_hook"] = "window.__gsCodeWrap===true" in PreviewPane._BLOCK_TOOLBAR_JS
        self.out["js_start_script"] = (
            "__gsCodeWrap" in inspect.getsource(PreviewPane.set_code_block_wrap)
            and "evaluate_javascript" in inspect.getsource(PreviewPane.set_code_block_wrap)
        )
        self.out["page_creation_hook"] = (
            "_apply_code_block_wrap_state" in inspect.getsource(type(w))
        )
        GLib.timeout_add(200, self.s4_turn_off)
        return False

    def s4_turn_off(self) -> bool:
        w = self.app.window
        w.set_code_block_wrap(False)
        self.out["attr_off"] = w._code_block_wrap is False
        self.out["meta_off"] = (w.store.get_meta("code_block_wrap", "0") or "0") != "1"
        page = w._current_page()
        self.out["page_off"] = page.preview._code_block_wrap is False
        print(json.dumps(self.out, ensure_ascii=False, indent=1), flush=True)
        w.close()
        self.app.quit()
        return False

    def run(self) -> None:
        GLib.timeout_add(1000, self.s0_default)
        GLib.timeout_add(20000, self.app.quit)
        self.app.run(["gscratchpad-codewrap-test"])


if __name__ == "__main__":
    CodeWrapGuiTest().run()
