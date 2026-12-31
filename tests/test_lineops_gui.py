"""行操作 + 菜单重构端到端测试。

用法：/usr/bin/python3 tests/test_lineops_gui.py
输出 JSON（ensure_ascii=False），全部断言为 true 即通过。独立 APP_ID + 临时
XDG_DATA_HOME；操作一律走真实动作路径（activate_action），断言用户可见结果
（文档文本 / 光标位置 / 菜单条目）。

覆盖：
1. 列编辑功能已删除（动作、菜单项、快捷键、右键菜单）；
2. 命令菜单「编辑」分组内所有 Markdown 项已删除；
3. 「行操作」分组与全部 17 条命令（10 操作 + 7 排序）；
4. 11 类行操作动作的真实执行、撤销/重做、边界 no-op。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import replace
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

from gi.repository import Gio, GLib  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad import lineops  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-lineops-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")

OLD_ACTIONS = ("line-prefix", "line-suffix", "sort-lines", "dedup-lines", "column-take")
NEW_ACTIONS = tuple(f"line-{op}" for op in lineops.LINE_OPS)
SORT_ACTIONS = tuple(f"line-sort('{m}')" for m in lineops.SORT_MODES)


class LineOpsTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}
        self.page = None

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["lineops-test"])

    def finish(self) -> None:
        print(json.dumps(self.out, ensure_ascii=False, default=str), flush=True)
        self.app.quit()

    # ------------------------------------------------------------------ 辅助

    @staticmethod
    def _text(page) -> str:
        b = page.buffer
        return b.get_text(b.get_start_iter(), b.get_end_iter(), False)

    @staticmethod
    def _cursor(page, line: int, offset: int = 0) -> None:
        it = page.buffer.get_start_iter()
        it.set_line(line)
        it.set_line_offset(offset)
        page.buffer.place_cursor(it)

    @staticmethod
    def _cursor_line(page) -> int:
        return page.buffer.get_iter_at_mark(page.buffer.get_insert()).get_line()

    @staticmethod
    def _select_lines(page, first: int, last_excl: int) -> None:
        """选中 [first, last_excl) 行：末端 iter 落在下一行行首（offset 0）。"""
        b = page.buffer
        s = b.get_start_iter()
        s.set_line(first)
        e = b.get_start_iter()
        e.set_line(last_excl)
        b.select_range(s, e)

    def _reset(self, text: str) -> None:
        self.page.buffer.set_text(text)
        self._cursor(self.page, 0, 0)

    def _fire(self, action: str, target: str | None = None) -> None:
        variant = GLib.Variant.new_string(target) if target is not None else None
        self.app.window.activate_action(f"win.{action}", variant)

    @staticmethod
    def _menu_labels(menu) -> list[str]:
        out: list[str] = []
        for i in range(menu.get_n_items()):
            v = menu.get_item_attribute_value(i, "label", None)
            if v is not None:
                out.append(v.get_string())
        return out

    @classmethod
    def _submenu(cls, menu, label: str):
        for i in range(menu.get_n_items()):
            v = menu.get_item_attribute_value(i, "label", None)
            if v is not None and v.get_string() == label:
                return menu.get_item_link(i, "submenu")
        return None

    # ------------------------------------------------------------------ 场景

    def s0_setup(self) -> bool:
        w = self.app.window
        doc = w.store.create_document("txt")
        self.page = w.add_tab(replace(doc, content="a\nb\nc\n"))
        w.tabview.set_selected_page(self.page.tab)

        # 1. 列编辑彻底删除
        self.out["old_actions_removed"] = all(
            w.lookup_action(n) is None for n in OLD_ACTIONS
        )
        self.out["new_actions_registered"] = all(
            w.lookup_action(n) is not None for n in NEW_ACTIONS
        )
        self.out["column_module_removed"] = not (PROJECT / "src/scratchpad/columnedit.py").exists()

        # 2. 命令菜单分组核对
        sections = {s.title: s for s in w._menu_sections()}
        self.out["sections_order"] = [s.title for s in w._menu_sections()]
        self.out["no_markdown_in_edit"] = not any(
            "Markdown" in c.label for c in sections["编辑"].items
        )
        self.out["no_column_in_tools"] = not any(
            "列编辑" in c.label for c in sections["工具"].items
        )
        line_section = sections["行操作"]
        self.out["line_section_count"] = len(line_section.items)
        self.out["line_section_labels"] = [c.label for c in line_section.items]
        self.out["no_markdown_label_in_line_section"] = not any(
            "Markdown" in c.label for c in line_section.items
        )
        self.out["all_sort_modes_present"] = {
            c.target for c in line_section.items if c.action == "win.line-sort"
        } == set(lineops.SORT_MODES)

        # 右键菜单顶层 7 项：编码与换行、行操作、历史版本、格式化排版、
        # 管道外部命令、简体→繁体、繁体→简体
        extra = self.page.view.get_extra_menu()
        self.out["extra_menu_items"] = extra is not None and extra.get_n_items() == 7
        ops_sub = self._submenu(extra, "行操作") if extra is not None else None
        sort_sub = self._submenu(ops_sub, "行排序") if ops_sub is not None else None
        self.out["context_has_lineops"] = ops_sub is not None
        self.out["context_no_column"] = extra is not None and "列编辑" not in self._menu_labels(extra)
        self.out["context_sort_modes"] = self._menu_labels(sort_sub) if sort_sub else []

        self.s1_duplicate_delete()
        return False

    def s1_duplicate_delete(self) -> None:
        self._reset("a\nb\nc\n")
        self._cursor(self.page, 1)
        # 闪动根因：整篇 delete+insert 重置全屏高亮；最小差异应「零删除、只插入 b\n」
        buf = self.page.buffer
        deleted: list[int] = []
        inserted: list[int] = []
        h_del = buf.connect(
            "delete-range",
            lambda _b, s, e: deleted.append(e.get_offset() - s.get_offset()),
        )
        h_ins = buf.connect(
            "insert-text", lambda _b, _pos, text, _n: inserted.append(len(text))
        )
        self._fire("line-duplicate")
        buf.disconnect(h_del)
        buf.disconnect(h_ins)
        self.out["duplicate"] = self._text(self.page) == "a\nb\nb\nc\n"
        self.out["duplicate_minimal_diff"] = deleted == [] and inserted == [2]
        self._fire("undo")
        self.out["duplicate_undo"] = self._text(self.page) == "a\nb\nc\n"
        self._cursor(self.page, 1)
        self._fire("line-delete")
        self.out["delete"] = self._text(self.page) == "a\nc\n"
        self._fire("undo")
        self.out["delete_undo"] = self._text(self.page) == "a\nb\nc\n"
        self.s2_move()

    def s2_move(self) -> None:
        self._reset("a\nb\nc\n")
        self._cursor(self.page, 1)
        self._fire("line-move-up")
        self.out["move_up"] = self._text(self.page) == "b\na\nc\n"
        self._cursor(self.page, 1)
        self._fire("line-move-down")
        self.out["move_down"] = self._text(self.page) == "b\nc\na\n"
        self._cursor(self.page, 0)
        before = self._text(self.page)
        self._fire("line-move-up")
        self.out["move_up_top_noop"] = self._text(self.page) == before
        self._cursor(self.page, 2)
        self._fire("line-move-down")
        self.out["move_down_bottom_noop"] = self._text(self.page) == before
        self.s3_split_join()

    def s3_split_join(self) -> None:
        self._reset("abcd\nefgh\n")
        self._cursor(self.page, 0, 2)
        self._fire("line-split")
        self.out["split"] = self._text(self.page) == "ab\ncd\nefgh\n"
        self.out["split_cursor_line"] = self._cursor_line(self.page) == 1
        self._select_lines(self.page, 0, 2)
        self._fire("line-join")
        self.out["join"] = self._text(self.page) == "ab cd\nefgh\n"
        self._cursor(self.page, 1)
        before = self._text(self.page)
        self._fire("line-join")
        self.out["join_last_noop"] = self._text(self.page) == before
        self.s4_insert()

    def s4_insert(self) -> None:
        self._reset("a\nb\n")
        self._cursor(self.page, 1)
        self._fire("line-insert-above")
        self.out["insert_above"] = self._text(self.page) == "a\n\nb\n"
        self.out["insert_above_cursor"] = self._cursor_line(self.page) == 1
        self._reset("a\nb\n")
        self._cursor(self.page, 0)
        self._fire("line-insert-below")
        self.out["insert_below"] = self._text(self.page) == "a\n\nb\n"
        self.out["insert_below_cursor"] = self._cursor_line(self.page) == 1
        self.s5_dedup_blank()

    def s5_dedup_blank(self) -> None:
        self._reset("b\na\nb\nc\n")
        self._fire("line-dedup")
        self.out["dedup_whole"] = self._text(self.page) == "b\na\nc\n"
        self._reset("a\n  \nb\n\n c \n")
        self._fire("line-blank")
        self.out["blank_whole"] = self._text(self.page) == "a\nb\n c \n"
        self._reset("head\nx\nx\ntail\n")
        self._select_lines(self.page, 1, 3)
        self._fire("line-dedup")
        self.out["dedup_selection"] = self._text(self.page) == "head\nx\ntail\n"
        self.s6_sort()

    def s6_sort(self) -> None:
        text = "b\nA\na\nB\n"
        self._reset(text)
        self._fire("line-sort", "case-asc")
        self.out["sort_case_asc"] = self._text(self.page) == "A\nB\na\nb\n"
        self._reset(text)
        self._fire("line-sort", "case-desc")
        self.out["sort_case_desc"] = self._text(self.page) == "b\na\nB\nA\n"
        self._reset(text)
        self._fire("line-sort", "icase-asc")
        self.out["sort_icase_asc"] = self._text(self.page) == "A\na\nb\nB\n"
        self._reset(text)
        self._fire("line-sort", "icase-desc")
        self.out["sort_icase_desc"] = self._text(self.page) == "b\nB\nA\na\n"

        self._reset("ccc\na\nbb\n")
        self._fire("line-sort", "length-asc")
        self.out["sort_length_asc"] = self._text(self.page) == "a\nbb\nccc\n"
        self._reset("ccc\na\nbb\n")
        self._fire("line-sort", "length-desc")
        self.out["sort_length_desc"] = self._text(self.page) == "ccc\nbb\na\n"

        self._reset("a\nb\nc\nd\n")
        self._fire("line-sort", "random")
        shuffled = self._text(self.page)
        self.out["sort_random_perm"] = sorted(shuffled.splitlines()) == ["a", "b", "c", "d"]

        self._reset("head\nb\na\ntail\n")
        self._select_lines(self.page, 1, 3)
        self._fire("line-sort", "case-asc")
        self.out["sort_selection"] = self._text(self.page) == "head\na\nb\ntail\n"
        self._fire("undo")
        self.out["sort_undo"] = self._text(self.page) == "head\nb\na\ntail\n"
        self.finish()
        return False


if __name__ == "__main__":
    LineOpsTest().run()
