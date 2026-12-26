# -*- coding: utf-8 -*-
"""菜单瘦身 / 改名 / HTML 大纲 GUI 冒烟测试（离线，无网络）。

覆盖：
- 视图组不再有「源码编辑模式 / 分屏预览模式 / 实时预览模式」三条命令
- 编辑组不再有「下一个标签页 / 上一个标签页」命令
- 工具组「清理并压缩数据库」改名到位，旧「清理孤儿文件」文案缺席
- 标签右键菜单三项为「复制目录路径、复制完整路径、重新加载文件」
- HTML 文档在右侧大纲浮层显示 h1..h6 大纲，纯预览点击走预览滚动跳转
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
gi.require_version("WebKit", "6.0")

from gi.repository import Gio, GLib  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.editor import MODE_PREVIEW  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-viewfmt-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")

HTML_DOC = (
    "<html><body>\n"
    "<h1>总览</h1>\n"
    "<p>正文</p>\n"
    "<h2>章节一</h2>\n"
    "<h3>小节</h3>\n"
    "</body></html>\n"
)


class ViewFmtGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["viewfmt-gui-test"])

    def finish(self) -> None:
        print(json.dumps(self.out, ensure_ascii=False), flush=True)
        self.w().close()

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    def _labels(self, section: str) -> list[str]:
        sec = [s for s in self.w()._menu_sections() if s.title == section][0]
        return [c.label for c in sec.items]

    def s0_setup(self) -> None:
        w = self.w()
        from scratchpad import paths
        standalone = [
            c.label for s in w._menu_sections()
            if not s.header and not s.search_only for c in s.items
        ]
        self.out["app_renamed"] = (
            paths.APP_NAME == "Inksolk" and w.get_title() == "Inksolk"
            and "关于 Inksolk" in standalone
        )
        self.out["cli_api_unchanged"] = (
            paths.APP_ID == "io.github.gscratchpad.Gscratchpad"
            and paths.DATA_DIR_NAME == "gscratchpad"
        )
        view = self._labels("视图")
        edit = self._labels("编辑")
        tool = self._labels("工具")
        self.out["view_modes_removed"] = not any(
            "模式" in t and ("源码" in t or "分屏" in t or "预览" in t) for t in view
        )
        self.out["edit_tab_nav_removed"] = not any(
            "下一个标签页" in t or "上一个标签页" in t for t in edit
        )
        self.out["tool_renamed"] = (
            "清理并压缩数据库" in tool
            and not any("清理孤儿文件" in t for t in tool)
        )
        model = w.tabview.get_menu_model()
        tab_labels = [model.get_item_attribute_value(i, "label").get_string()
                      for i in range(model.get_n_items())]
        self.out["tab_menu_labels"] = tab_labels
        self.out["tab_menu_renamed"] = tab_labels == [
            "复制目录路径", "复制完整路径", "重新加载文件"
        ]
        # HTML 文档 + 右侧大纲浮层
        w.outline_toggle.set_active(True)
        page = w.new_tab("html")
        page.buffer.set_text(HTML_DOC)
        w._outline_sig = None
        w._refresh_outline_now()
        self.at(0.5, self.s1_html_outline)

    def s1_html_outline(self) -> None:
        w = self.w()
        rows = []
        i = 0
        while (row := w.outline_panel.list.get_row_at_index(i)) is not None:
            rows.append(row)
            i += 1
        self.out["html_outline_rows"] = [r.heading.text for r in rows]
        self.out["html_outline_count"] = w.outline_panel.count.get_text()
        self.out["html_outline_ok"] = (
            [r.heading.text for r in rows] == ["总览", "章节一", "小节"]
            and "3" in w.outline_panel.count.get_text()
        )
        # 纯预览下点击第二个标题 → 走预览滚动，不移动源码光标
        w.set_mode(MODE_PREVIEW)
        page = w._current_page()
        before = page.buffer.get_iter_at_mark(page.buffer.get_insert()).get_line()
        if len(rows) >= 2:
            rows[1].emit("activate")
        after = page.buffer.get_iter_at_mark(page.buffer.get_insert()).get_line()
        self.out["html_preview_jump_no_cursor_move"] = before == after
        self.out["html_preview_pending_heading"] = page.preview._pending_heading
        self.at(0.2, self.finish)


if __name__ == "__main__":
    ViewFmtGuiTest().run()
