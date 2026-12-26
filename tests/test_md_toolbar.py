"""Markdown 纯图标工具栏 + 标签右键菜单 GUI 冒烟测试。

覆盖：
- 标题栏开关（主题左侧、默认关闭）+ 第二行常驻工具栏
- 29 个按钮全部纯图标（无文字）、图标可加载、7 条分组分隔线
- 撤销/重做按钮触发与敏感态联动
- 包裹类（含 HTML 标签对）：包裹 / 选区去壳 / 邻接标记去壳
- 标题 H1～H6：加 → 同级去 → 异级换
- 行前缀类：无序 / 有序编号 / 引用 / 待办与已完成互切
- 链接、图片、分割线、GFM 表格、代码块、Mermaid、公式、提示块
- 预览模式图标与标题栏按钮去阴影类
- Ctrl+B / Ctrl+I 加速键登记
- 标签右键菜单：三项 + 按关联文件启用/禁用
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

from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.editor import EditorPage  # noqa: E402
from scratchpad import mdicons  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-mdgui-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")


class MdGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["md-gui-test"])

    def finish(self) -> None:
        print(json.dumps(self.out, ensure_ascii=False), flush=True)
        self.w().close()

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    def text(self) -> str:
        b = self.page.buffer
        return b.get_text(b.get_start_iter(), b.get_end_iter(), False)

    def set_text(self, text: str, cursor: int | None = None) -> None:
        b = self.page.buffer
        b.set_text(text)
        if cursor is not None:
            b.place_cursor(b.get_iter_at_offset(cursor))

    def select(self, start: int, end: int) -> None:
        b = self.page.buffer
        b.select_range(b.get_iter_at_offset(start), b.get_iter_at_offset(end))

    def click(self, kind: str) -> None:
        self.w().md_tool_buttons[kind].emit("clicked")

    # ------------------------------------------------------------------ steps

    def s0_setup(self) -> None:
        w = self.w()
        self.page = w.new_tab("md")
        b = self.page.buffer

        # 标题栏开关（ToggleButton 排在「主题」左侧，默认关闭）
        md_btn = getattr(w, "md_toggle", None)
        self.out["header_md_toggle"] = isinstance(md_btn, Gtk.ToggleButton)
        self.out["toggle_default_off"] = not md_btn.get_active()
        self.out["no_editor_float_key"] = not hasattr(self.page, "_md_key")
        self.out["no_header_popover"] = not hasattr(w, "md_button")
        # 标题栏按钮配色/阴影统一：预览图标改用用户自定义 PNG（按主题重着色）
        preview_child = w._mode_buttons["preview"].get_child()
        self.out["preview_icon_unified"] = (
            isinstance(preview_child, Gtk.Image)
            and isinstance(preview_child.get_paintable(), Gdk.Texture)
        )
        self.out["header_no_shadow_class"] = (
            "md-header-btn" in w.md_toggle.get_css_classes()
            and "md-header-btn" in w.typewriter_button.get_css_classes()
            and all(
                "md-header-btn" in btn.get_css_classes()
                for btn in w._mode_buttons.values()
            )
        )

        # 第二行工具栏：水平单行 Box、默认隐藏、md-row 主题变量类
        row = getattr(w, "md_row", None)
        self.out["row_single_box"] = (
            isinstance(row, Gtk.Box)
            and row.get_orientation() == Gtk.Orientation.HORIZONTAL
        )
        self.out["row_hidden_initially"] = not row.get_visible()
        self.out["row_theme_class"] = "md-row" in row.get_css_classes()

        children = list(row)
        buttons = [c for c in children if isinstance(c, Gtk.Button)]
        seps = [c for c in children if isinstance(c, Gtk.Separator)]
        self.out["toolbar_buttons"] = len(buttons)
        self.out["group_separators"] = len(seps)
        self.out["button_order"] = list(w.md_tool_buttons) == [
            kind for _icon, kind in EditorPage.MD_BUTTONS
        ]
        # 每个按钮只用图标（无 label），图标均可在当前主题加载
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        self.out["all_icon_only"] = all(
            btn.get_label() is None
            and isinstance(btn.get_child(), Gtk.Image)
            and btn.get_child().get_icon_name() == icon
            and theme.has_icon(icon)
            for btn, (icon, _kind) in zip(buttons, EditorPage.MD_BUTTONS)
        )
        # MDI 标准素材完整性（1.18.29 起图标不再自绘）
        self.out["mdi_assets_complete"] = all(
            (mdicons.mdi_dir() / f"{name}.svg").is_file()
            for name in mdicons._KIND_TO_MDI.values()
        )
        # 运行时注册的图标与 MDI 原始素材逐字节一致（只改名不改动内容）
        if mdicons._DIR is not None:
            runtime = (
                mdicons._DIR / "symbolic" / "actions" / "ink-md-bold-symbolic.svg"
            ).read_bytes()
            source = (mdicons.mdi_dir() / "format-bold.svg").read_bytes()
            self.out["mdi_assets_verbatim"] = runtime == source
        else:
            self.out["mdi_assets_verbatim"] = False
        self.out["all_tooltips"] = all(btn.get_tooltip_text() for btn in buttons)

        # 开关链路：打开 → 常驻显示 → 点格式按钮不收回 → 关闭收回
        md_btn.set_active(True)
        self.out["row_shown_on_toggle"] = row.get_visible()
        self.out["scroll_shown_on_toggle"] = w.md_row_scroll.get_visible()
        self.out["persist_on"] = w.store.get_meta("md_toolbar_visible") == "1"

        # 撤销 / 重做：点加粗后点撤销 → 还原，再点重做 → 恢复
        self.set_text("hi", 2)
        self.click("bold")
        self.out["bold_via_button"] = self.text()
        self.click("undo")
        self.out["undo_via_button"] = self.text()
        self.click("redo")
        self.out["redo_via_button"] = self.text()
        self.out["row_kept_after_format"] = row.get_visible()
        md_btn.set_active(False)
        self.out["row_hidden_on_untoggle"] = not row.get_visible()
        self.out["scroll_hidden_on_untoggle"] = not w.md_row_scroll.get_visible()
        self.out["persist_off"] = w.store.get_meta("md_toolbar_visible") == "0"

        # 包裹类：无选区 → 插入标记对并停在中间
        self.set_text("hello", 5)
        self.page.md_format("bold")
        self.out["wrap_insert"] = self.text()

        # 选区去壳：**hello** 选中内文 hello 再按一次 → 标记移除
        self.set_text("**hello**")
        self.select(2, 7)
        self.page.md_format("bold")
        self.out["wrap_undress"] = self.text()

        # 邻接标记去壳：选中 ** 内文 ** 中的文字，两侧紧邻标记
        self.set_text("**ab**")
        self.select(2, 4)
        self.page.md_format("bold")
        self.out["adjacent_undress"] = self.text()

        # 包裹类：选中文本加标记，再选中内文去壳（含 HTML 标签对）
        for kind, left, right in (
            ("sup", "<sup>", "</sup>"),
            ("sub", "<sub>", "</sub>"),
            ("underline", "<u>", "</u>"),
            ("highlight", "==", "=="),
            ("strike", "~~", "~~"),
            ("inline-code", "`", "`"),
        ):
            self.set_text("x")
            self.select(0, 1)
            self.page.md_format(kind)
            self.out[f"wrap_{kind}"] = self.text()
            self.select(len(left), len(left) + 1)
            self.page.md_format(kind)
            self.out[f"undress_{kind}"] = self.text()

        # 标题 H1～H6：加 → 同级去 → 异级换
        for n in range(1, 7):
            self.set_text("标题", 0)
            self.page.md_format(f"h{n}")
            self.out[f"h{n}_add"] = self.text()
            self.page.md_format(f"h{n}")
            self.out[f"h{n}_remove"] = self.text()
        self.set_text("# 标题", 0)
        self.page.md_format("h4")
        self.out["h1_to_h4"] = self.text()

        # 行前缀类：无序 / 有序编号 / 引用 / 待办与已完成互切
        self.set_text("甲\n乙")
        self.select(0, 3)
        self.page.md_format("bullet")
        self.out["bullet_add"] = self.text()
        self.select(0, len(self.text()))
        self.page.md_format("bullet")
        self.out["bullet_remove"] = self.text()

        self.set_text("甲\n乙\n丙")
        self.select(0, 6)
        self.page.md_format("number")
        self.out["number"] = self.text()

        self.set_text("买牛奶")
        self.page.md_format("todo")
        self.out["todo"] = self.text()
        self.page.md_format("todo-done")
        self.out["todo_done"] = self.text()
        self.page.md_format("todo-done")
        self.out["todo_done_remove"] = self.text()
        self.page.md_format("todo")
        self.page.md_format("quote")
        self.out["todo_quote"] = self.text()

        # 链接 / 图片：有选区与无选区
        self.set_text("示例")
        self.select(0, 2)
        self.page.md_format("link")
        self.out["link_sel"] = self.text()
        self.set_text("", 0)
        self.page.md_format("link")
        self.out["link_empty"] = self.text()
        self.set_text("猫")
        self.select(0, 1)
        self.page.md_format("image")
        self.out["image_sel"] = self.text()
        self.set_text("", 0)
        self.page.md_format("image")
        self.out["image_empty"] = self.text()

        # 分割线、GFM 表格、代码块、Mermaid、公式、提示块
        self.set_text("正文", 2)
        self.page.md_format("hr")
        self.out["hr"] = self.text()
        self.set_text("", 0)
        self.page.md_format("table")
        self.out["table"] = self.text()
        self.set_text("", 0)
        self.page.md_format("code-block")
        self.out["codeblock_empty"] = self.text()
        self.set_text("", 0)
        self.page.md_format("mermaid")
        self.out["mermaid"] = self.text()
        self.set_text("", 0)
        self.page.md_format("math")
        self.out["math"] = self.text()
        self.set_text("", 0)
        self.page.md_format("callout")
        self.out["callout"] = self.text()

        # 加速键登记
        self.out["accel_b"] = bool(self.app.get_accels_for_action("win.md-format::bold"))
        self.out["accel_i"] = bool(self.app.get_accels_for_action("win.md-format::italic"))

        # 标签右键菜单：三项 + 未关联文件时禁用
        model = w.tabview.get_menu_model()
        self.out["tab_menu_items"] = model.get_n_items() if model else 0
        w._on_tab_menu_setup(w.tabview, w.tabview.get_selected_page())
        self.out["copy_disabled_when_unlinked"] = not (
            w._act_tab_copy_dir.get_enabled() and w._act_tab_copy_full.get_enabled()
        )
        w.store.set_source_path(self.page.doc_id, "/tmp/demo/笔记.md")
        w._on_tab_menu_setup(w.tabview, w.tabview.get_selected_page())
        self.out["copy_enabled_when_linked"] = (
            w._act_tab_copy_dir.get_enabled() and w._act_tab_copy_full.get_enabled()
        )

        self.at(0.3, self.s1_position)
        self.at(0.9, self.finish)

    def s1_position(self) -> None:
        """布局稳定后再测标题栏按钮顺序（过早测坐标全为 0）。"""
        w = self.w()
        header = w.md_toggle.get_parent()
        _okm, rm = Gtk.Widget.compute_bounds(w.md_toggle, header)
        _okt, rt = Gtk.Widget.compute_bounds(w.theme_button, header)
        _oks, rs = Gtk.Widget.compute_bounds(w.sync_button, header)
        # 位置：md 开关 x < 主题 x < 同步 x（排在「主题」左侧）
        self.out["toggle_left_of_theme"] = rm.origin.x < rt.origin.x < rs.origin.x


if __name__ == "__main__":
    MdGuiTest().run()
