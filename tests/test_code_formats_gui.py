"""代码/标记格式端到端 GUI 冒烟测试（1.18.35）。

覆盖：
- 打开 xml/kml/json/py/sh 文件 → format 判定正确、GtkSource 语言高亮就位
- 切换格式后高亮跟随、折叠策略随之更新
- 代码格式预览走 Pygments 整篇高亮（.codehilite）
- 格式菜单覆盖全部注册格式
- 行号左对齐 + 折叠箭头列右对齐，间距恒定收紧
- 打开过滤器含「代码 / 标记 / 数据」
使用临时 XDG_DATA_HOME，不触碰真实数据目录。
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

from gi.repository import Gio, GLib, Gtk, GtkSource  # noqa: E402

from scratchpad import formats  # noqa: E402
from scratchpad.application import ScratchpadApp  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-codefmt-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")
FILES = TMP / "files"
FILES.mkdir(exist_ok=True)

SAMPLES = {
    "a.xml": ("xml", "<root><a/></root>"),
    "b.kml": ("kml", "<kml><Document/></kml>"),
    "c.json": ("json", '{"a": 1}'),
    "d.py": ("py", "def f(x):\n    return x\n"),
    "e.sh": ("sh", "echo hi\n"),
}


class CodeFormatsTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["code-formats-gui-test"])

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    def finish(self) -> None:
        print(json.dumps(self.out, ensure_ascii=False), flush=True)
        self.w().close()
        self.app.quit()

    # ------------------------------------------------------------------ steps

    def s0_setup(self) -> None:
        for name, (_, content) in SAMPLES.items():
            (FILES / name).write_text(content, encoding="utf-8")
        w = self.w()
        w.open_file_paths([str(FILES / n) for n in SAMPLES])
        self.at(0.8, self.s1_format_and_highlight)

    def s1_format_and_highlight(self) -> None:
        w = self.w()
        by_title: dict = {}
        for page in w._pages.values():
            src = w.store.source_path_of(page.doc_id)
            if src:
                by_title[Path(src).name] = page
        all_ok = True
        detail = {}
        for name, (expected_fmt, _) in SAMPLES.items():
            page = by_title.get(name)
            lang = page.buffer.get_language() if page else None
            lang_id = lang.get_id() if lang else ""
            expected_lang = formats.lang_for_format(expected_fmt)
            ok = (
                page is not None
                and page.format == expected_fmt
                and lang_id == expected_lang
            )
            all_ok = all_ok and ok
            detail[name] = {
                "fmt": page.format if page else None,
                "lang": lang_id,
                "ok": ok,
            }
        self.out["open_format_and_highlight"] = all_ok
        self.out["open_detail"] = detail

        # 切换格式后高亮跟随（py → json）：先选中目标标签
        py_page = by_title["d.py"]
        w.tabview.set_selected_page(py_page.tab)
        w.activate_action("win.set-format", GLib.Variant.new_string("json"))
        lang = py_page.buffer.get_language()
        self.out["switch_format_highlight"] = (
            py_page.format == "json"
            and lang is not None
            and lang.get_id() == "json"
        )
        # 折叠策略随之更新为 brace
        self.out["folding_strategy_brace"] = py_page._folding._strategy == "brace"

        # 预览 Pygments 高亮
        w.tabview.set_selected_page(py_page.tab)
        w.activate_action("win.view-mode", GLib.Variant.new_string("preview"))
        self.at(0.8, self.s2_preview_dom)

    def s2_preview_dom(self) -> None:
        page = self.w()._current_page()
        view = page.preview._view
        self._tries = 0

        def done(v, result, _d):
            try:
                val = v.evaluate_javascript_finish(result)
                text = val.to_string() if val else ""
            except GLib.Error:
                text = ""
            self._tries += 1
            if ("codehilite" in text and "<span class=" in text) or self._tries > 20:
                self.out["preview_pygments"] = (
                    "codehilite" in text and "<span class=" in text
                )
                self.s3_menu_and_gutter()
            else:
                GLib.timeout_add(120, self.s2_preview_dom)

        if view is None:
            self.out["preview_pygments"] = False
            self.s3_menu_and_gutter()
        else:
            view.evaluate_javascript(
                "document.body ? document.body.innerHTML : ''", -1, None, None, None, done, None
            )

    def s3_menu_and_gutter(self) -> None:
        w = self.w()
        menu = w._build_format_menu()
        count = 0
        for i in range(menu.get_n_items()):
            link = menu.get_item_link(i, "section")
            if link is not None:
                count += link.get_n_items()
        self.out["format_menu_all"] = count == len(formats.FORMAT_ORDER)
        self.out["format_menu_count"] = count

        filters = w._build_open_filters()
        names = [filters.get_item(i).get_name() for i in range(filters.get_n_items())]
        self.out["open_filter_code"] = "代码 / 标记 / 数据" in names

        # 切回源码模式后 gutter 才映射（preview 模式下宽为 0）
        w.activate_action("win.view-mode", GLib.Variant.new_string("source"))
        self.at(0.3, self.s4_gutter)

    def s4_gutter(self) -> None:
        page = self.w()._current_page()
        gutter = page.view.get_gutter(Gtk.TextWindowType.LEFT)
        line_renderer = None
        fold_renderer = None
        ch = gutter.get_first_child()
        while ch is not None:
            if isinstance(ch, GtkSource.GutterRenderer) and ch is not page._fold_renderer:
                line_renderer = ch
            elif ch is page._fold_renderer:
                fold_renderer = ch
            ch = ch.get_next_sibling()
        self.out["gutter_line_left_aligned"] = (
            line_renderer is not None and line_renderer.get_property("xalign") == 0.0
        )
        self.out["gutter_arrow_right_aligned"] = (
            fold_renderer is not None and fold_renderer.get_property("xalign") == 1.0
        )
        self.out["gutter_width"] = gutter.get_width()
        self.out["fold_width"] = fold_renderer.get_width() if fold_renderer else None
        self.out["gutter_tight"] = (
            gutter.get_width() <= 56
            and fold_renderer is not None and fold_renderer.get_width() == 14
        )
        self.finish()


if __name__ == "__main__":
    CodeFormatsTest().run()
