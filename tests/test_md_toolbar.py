"""Markdown 悬浮工具条 + 标签右键菜单 GUI 冒烟测试（修订四十二）。

覆盖：
- 悬浮键（MenuButton）存在于编辑区 Overlay，工具条按钮数正确
- md_format 包裹类：包裹 / 选区去壳 / 邻接标记去壳
- md_format 标题类：加 → 同级去 → 异级换
- md_format 行前缀类：无序 / 有序编号 / 待办 / 引用
- 链接与代码块
- Ctrl+B / Ctrl+I 加速键登记
- 标签右键菜单：两项 + 按关联文件启用/禁用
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

from gi.repository import Gio, GLib, Gtk  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402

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

    # ------------------------------------------------------------------ steps

    def s0_setup(self) -> None:
        w = self.w()
        self.page = w.new_tab("md")
        b = self.page.buffer

        # 悬浮键与工具条结构（1.18.0：键内嵌单行科技风玻璃条）
        key = getattr(self.page, "_md_key", None)
        bar = getattr(self.page, "_md_bar", None)
        btns = getattr(self.page, "_md_btns", None)
        top = getattr(self.page, "_md_top", None)
        self.out["md_key"] = isinstance(key, Gtk.ToggleButton)
        self.out["md_key_top_left"] = (
            top is not None
            and top.get_halign() == Gtk.Align.START
            and top.get_valign() == Gtk.Align.START
        )
        self.out["key_in_bar_single_row"] = (
            isinstance(bar, Gtk.Box)
            and bar.get_orientation() == Gtk.Orientation.HORIZONTAL
            and list(bar)[0] is key
            and list(bar)[1] is btns
        )
        self.out["tech_glass_style"] = (
            "md-bar" in bar.get_css_classes() and "md-key" in key.get_css_classes()
        )
        self.out["btns_hidden_initially"] = not btns.get_visible()
        try:
            n_buttons = sum(
                isinstance(c, Gtk.Button) for c in list(btns.observe_children())
            )
        except Exception:  # noqa: BLE001
            n_buttons = -1
        self.out["toolbar_buttons"] = n_buttons
        # 点击式持久化链路：点键展开 → 点格式按钮保持 → 再点键收回
        key.set_active(True)
        self.out["bar_open_on_key"] = btns.get_visible()
        fmt_btn = next(c for c in list(btns) if isinstance(c, Gtk.Button))
        fmt_btn.emit("clicked")
        self.out["bar_kept_after_format"] = btns.get_visible()
        key.set_active(False)
        self.out["bar_closed_on_key"] = not btns.get_visible()

        # 包裹：无选区 → 插入标记对并停在中间
        b.set_text("hello")
        b.place_cursor(b.get_iter_at_offset(5))
        self.page.md_format("bold")
        self.out["wrap_insert"] = b.get_text(b.get_start_iter(), b.get_end_iter(), False)

        # 选区去壳：**hello** 选中内文 hello 再按一次 → 标记移除
        b.set_text("**hello**")
        b.select_range(b.get_iter_at_offset(2), b.get_iter_at_offset(7))
        self.page.md_format("bold")
        self.out["wrap_undress"] = b.get_text(b.get_start_iter(), b.get_end_iter(), False)

        # 邻接标记去壳：选中 ** 内文 ** 中的文字，两侧紧邻标记
        b.set_text("**ab**")
        b.select_range(b.get_iter_at_offset(2), b.get_iter_at_offset(4))
        self.page.md_format("bold")
        self.out["adjacent_undress"] = b.get_text(b.get_start_iter(), b.get_end_iter(), False)

        # 标题：加 → 同级去 → 异级换
        b.set_text("标题")
        b.place_cursor(b.get_iter_at_offset(0))
        self.page.md_format("h1")
        t = b.get_text(b.get_start_iter(), b.get_end_iter(), False)
        self.out["h1_add"] = t
        self.page.md_format("h1")
        self.out["h1_remove"] = b.get_text(b.get_start_iter(), b.get_end_iter(), False)
        b.set_text("# 标题")
        b.place_cursor(b.get_iter_at_offset(0))
        self.page.md_format("h2")
        self.out["h1_to_h2"] = b.get_text(b.get_start_iter(), b.get_end_iter(), False)

        # 无序列表：两行加 → 再按去
        b.set_text("甲\n乙")
        b.select_range(b.get_iter_at_offset(0), b.get_iter_at_offset(3))
        self.page.md_format("bullet")
        self.out["bullet_add"] = b.get_text(b.get_start_iter(), b.get_end_iter(), False)
        # 重新选区（行操作后光标停在编辑位置），再按一次 → 全部去壳
        b.select_range(b.get_start_iter(), b.get_end_iter())
        self.page.md_format("bullet")
        self.out["bullet_remove"] = b.get_text(b.get_start_iter(), b.get_end_iter(), False)

        # 有序列表编号
        b.set_text("甲\n乙\n丙")
        b.select_range(b.get_iter_at_offset(0), b.get_iter_at_offset(6))
        self.page.md_format("number")
        self.out["number"] = b.get_text(b.get_start_iter(), b.get_end_iter(), False)

        # 待办
        b.set_text("买牛奶")
        b.place_cursor(b.get_iter_at_offset(0))
        self.page.md_format("todo")
        self.out["todo"] = b.get_text(b.get_start_iter(), b.get_end_iter(), False)

        # 引用
        self.page.md_format("quote")
        self.out["todo_quote"] = b.get_text(b.get_start_iter(), b.get_end_iter(), False)

        # 链接：有选区
        b.set_text("示例")
        b.select_range(b.get_iter_at_offset(0), b.get_iter_at_offset(2))
        self.page.md_format("link")
        self.out["link_sel"] = b.get_text(b.get_start_iter(), b.get_end_iter(), False)

        # 代码块：无选区
        b.set_text("")
        b.place_cursor(b.get_start_iter())
        self.page.md_format("code-block")
        self.out["codeblock_empty"] = b.get_text(b.get_start_iter(), b.get_end_iter(), False)

        # 加速键登记
        accels_b = self.app.get_accels_for_action("win.md-format::bold")
        accels_i = self.app.get_accels_for_action("win.md-format::italic")
        self.out["accel_b"] = bool(accels_b)
        self.out["accel_i"] = bool(accels_i)

        # 标签右键菜单：模型两项 + 未关联文件时禁用
        model = w.tabview.get_menu_model()
        self.out["tab_menu_items"] = model.get_n_items() if model else 0
        w._on_tab_menu_setup(w.tabview, w.tabview.get_selected_page())
        self.out["copy_disabled_when_unlinked"] = not (
            w._act_tab_copy_dir.get_enabled() and w._act_tab_copy_full.get_enabled()
        )
        # 关联本机文件后应启用
        w.store.set_source_path(self.page.doc_id, "/tmp/demo/笔记.md")
        w._on_tab_menu_setup(w.tabview, w.tabview.get_selected_page())
        self.out["copy_enabled_when_linked"] = (
            w._act_tab_copy_dir.get_enabled() and w._act_tab_copy_full.get_enabled()
        )

        self.at(0.3, self.finish)


if __name__ == "__main__":
    MdGuiTest().run()
