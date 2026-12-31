"""预览页段落/代码块折叠展开 + 换行符平铺 GUI 测试（1.18.49）。

用法：/usr/bin/python3 tests/test_preview_fold_gui.py
输出 JSON（ensure_ascii=False），全部断言键为 true 即通过。

覆盖：
1. 预览 JS 具备折叠单元、__gsFoldAll、foldstate 上报；
2. 实机 WebKit DOM：标题段落按钮、代码块按钮生成，点击 toggles class；
3. window.__gsFoldAll(true/false) 一键折叠/展开，foldstate 回传计数；
4. 预览折叠与编辑器折叠各自独立（源码 _folding 不受影响）；
5. 窗口层一键入口在预览模式分派到 preview.fold_all；
6. 右键「编码与换行」子菜单中换行符已平铺（无二级「换行符」子菜单）。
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

from gi.repository import Gio, GLib, WebKit  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.preview import PreviewPane  # noqa: E402

TMP = tempfile.mkdtemp(prefix="gscratchpad-previewfold-test-")
os.environ["XDG_DATA_HOME"] = TMP

MD_TEXT = (
    "# 一级标题\n\n第一段内容\n\n"
    "## 二级标题\n\n第二段内容\n\n"
    "```python\nprint('hello')\nprint('world')\n```\n\n"
    "结尾段落\n"
)


class PreviewFoldGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict = {}
        self._probe_step = 0

    def _eval(self, js: str, cb) -> None:
        view = self.app.window._current_page().preview._view
        view.evaluate_javascript(js, -1, None, None, None, cb, None)

    def _finish(self) -> None:
        self.out["all_pass"] = all(
            v is True for k, v in self.out.items() if not k.startswith("_")
        )
        print(json.dumps(self.out, ensure_ascii=False, indent=1), flush=True)
        self.app.window.close()
        self.app.quit()

    def s0_setup(self) -> bool:
        w = self.app.window
        js = PreviewPane._BLOCK_TOOLBAR_JS
        self.out["js_fold_units"] = "window.__gsFoldUnits=[]" in js
        self.out["js_fold_all"] = "window.__gsFoldAll=function(on)" in js
        self.out["js_foldstate"] = "messageHandlers.foldstate.postMessage" in js
        self.out["js_iife_heading"] = "})(hs[h]);}" in js
        self.out["css_code_fold"] = ".gs-blockwrap.gs-folded > pre{display:none" in PreviewPane._BLOCK_TOOLBAR_CSS
        self.out["css_section_fold"] = ".gs-sec-folded{display:none" in PreviewPane._BLOCK_TOOLBAR_CSS

        # 换行符平铺检查：右键「编码与换行」菜单直接含 LF / CRLF，无二级「换行符」
        page = w._current_page()
        extra = page.view.get_extra_menu()
        def item_label(model, i):
            it = model.iterate_item_attributes(i)
            while it.next():
                if it.get_name() == "label":
                    return it.get_value().unpack()
            return ""

        enc_model = None
        for i in range(extra.get_n_items()):
            if item_label(extra, i) == "编码与换行":
                enc_model = extra.get_item_link(i, "submenu")
                break
        labels = []
        submenus = []
        if enc_model is not None:
            for i in range(enc_model.get_n_items()):
                label = item_label(enc_model, i)
                labels.append(label)
                if enc_model.get_item_link(i, "submenu") is not None:
                    submenus.append(label)
        self.out["encoding_flat_lf"] = any("LF" in s for s in labels)
        self.out["encoding_flat_crlf"] = any("CRLF" in s for s in labels)
        self.out["encoding_no_submenu"] = len(submenus) == 0

        # 切到预览模式并加载 Markdown
        w.set_mode("preview")
        page.buffer.set_text(MD_TEXT)
        page.set_format("md")
        page.refresh_preview(force=True)
        GLib.timeout_add(1800, self.s1_dom_probe)
        return False

    def s1_dom_probe(self) -> bool:
        page = self.app.window._current_page()
        self.out["preview_view_created"] = page.preview._view is not None
        if page.preview._view is None:
            self._finish()
            return False
        self._eval(
            "(function(){return JSON.stringify({"
            "hasFoldAll:typeof window.__gsFoldAll==='function',"
            "units:window.__gsFoldUnits?window.__gsFoldUnits.length:-1,"
            "preBtns:document.querySelectorAll('.gs-blockwrap .gs-fold-btn').length,"
            "headBtns:document.querySelectorAll('.gs-fold-wrap > h1 > .gs-fold-btn,"
            ".gs-fold-wrap > h2 > .gs-fold-btn').length"
            "});})()",
            self.on_dom_result,
        )
        return False

    def on_dom_result(self, _view, result, _data) -> None:
        try:
            val = _view.evaluate_javascript_finish(result)
            d = json.loads(val.to_string())
        except Exception as exc:  # noqa: BLE001
            self.out["dom_probe_error"] = str(exc)
            self._finish()
            return
        self.out["_dom_probe"] = d
        # MutationObserver 80ms 防抖 + 页面 load，DOM 可能尚未增强完成，等待重试
        if (d.get("units", 0) < 3 or d.get("preBtns", 0) < 1
                or d.get("headBtns", 0) < 2) and self._probe_step < 8:
            self._probe_step += 1
            GLib.timeout_add(400, self.s1_dom_probe)
            return
        self.out["dom_has_fold_all"] = d.get("hasFoldAll") is True
        self.out["dom_units_ge_3"] = d.get("units", 0) >= 3
        self.out["dom_pre_fold_btn"] = d.get("preBtns") == 1
        self.out["dom_head_fold_btns"] = d.get("headBtns") == 2
        # 点击一个标题折叠按钮，验证段落折叠 class 生效
        self._eval(
            "(function(){var b=document.querySelector('.gs-fold-wrap > h1 > .gs-fold-btn');"
            "if(!b)return 'no-btn';b.click();"
            "var hd=b.parentNode;var sec=hd.nextElementSibling;"
            "return sec&&sec.classList.contains('gs-sec-folded')?'ok':'no-class';})()",
            self.on_single_fold,
        )

    def on_single_fold(self, _view, result, _data) -> None:
        try:
            val = _view.evaluate_javascript_finish(result)
            self.out["dom_single_section_fold"] = val.to_string() == "ok"
        except Exception as exc:  # noqa: BLE001
            self.out["dom_single_fold_err"] = str(exc)
        GLib.timeout_add(300, self.s2_fold_all)

    def s2_fold_all(self) -> bool:
        w = self.app.window
        page = w._current_page()
        # 走窗口层一键入口（预览模式应分派到 preview）
        w._fold_all()
        self._eval(
            "(function(){return JSON.stringify({"
            "foldedCode:document.querySelectorAll('.gs-blockwrap.gs-folded').length,"
            "foldedSec:document.querySelectorAll('.gs-sec-folded').length,"
            "btnExpanded:Array.prototype.every.call(document.querySelectorAll('.gs-fold-btn'),"
            "function(b){return b.textContent==='展开';})"
            "});})()",
            self.on_fold_all_result,
        )
        return False

    def on_fold_all_result(self, _view, result, _data) -> None:
        try:
            val = _view.evaluate_javascript_finish(result)
            d = json.loads(val.to_string())
        except Exception as exc:  # noqa: BLE001
            self.out["fold_all_err"] = str(exc)
            self._finish()
            return
        self.out["fold_all_code"] = d.get("foldedCode") == 1
        self.out["fold_all_sections"] = d.get("foldedSec") >= 2
        self.out["fold_all_btn_label"] = d.get("btnExpanded") is True
        GLib.timeout_add(300, self.s3_state_check)

    def s3_state_check(self) -> bool:
        w = self.app.window
        page = w._current_page()
        self.out["_fold_count"] = page.preview._fold_count
        self.out["preview_fold_count_reported"] = page.preview._fold_count >= 3
        self.out["preview_has_folds"] = page.preview.has_folds() is True
        self.out["fold_button_label_expanded"] = w.fold_button.get_label() == "展开"
        # Q2A：源码折叠态独立，未被预览折叠影响
        self.out["source_folding_independent"] = page._folding.has_folds() is False
        # 一键展开
        w._unfold_all()
        self._eval(
            "(function(){return JSON.stringify({"
            "folded:document.querySelectorAll('.gs-folded,.gs-sec-folded').length"
            "});})()",
            self.on_unfold_result,
        )
        return False

    def on_unfold_result(self, _view, result, _data) -> None:
        try:
            val = _view.evaluate_javascript_finish(result)
            d = json.loads(val.to_string())
            self.out["unfold_all_zero"] = d.get("folded") == 0
        except Exception as exc:  # noqa: BLE001
            self.out["unfold_err"] = str(exc)
        GLib.timeout_add(300, self.s4_final)

    def s4_final(self) -> bool:
        w = self.app.window
        self.out["fold_button_label_fold"] = w.fold_button.get_label() == "折叠"
        self._finish()
        return False

    def run(self) -> None:
        GLib.timeout_add(1000, self.s0_setup)
        GLib.timeout_add(25000, self.app.quit)
        self.app.run(["gscratchpad-previewfold-test"])


if __name__ == "__main__":
    PreviewFoldGuiTest().run()
