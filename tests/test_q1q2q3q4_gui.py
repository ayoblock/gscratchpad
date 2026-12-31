"""1.18.48 四项功能端到端 GUI 测试：选区统计 / 编码换行 / 行操作 / 一键折叠。

用法：/usr/bin/python3 tests/test_q1q2q3q4_gui.py
输出 JSON（ensure_ascii=False），全部断言 true 即通过。独立 XDG_DATA_HOME；
走真实 GAction 路径，断言用户可见结果（状态栏文本 / 磁盘字节 / buffer 文本）。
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
from scratchpad import doc_encoding  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-q1q4-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")


class Q1Q4Test:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}
        self.page = None
        self.target = TMP / "sample.md"

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["q1q4-test"])

    def finish(self) -> None:
        self.app.window.close()
        print(json.dumps(self.out, ensure_ascii=False), flush=True)

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    def _fire(self, action: str, target: str | None = None) -> None:
        variant = GLib.Variant.new_string(target) if target is not None else None
        self.app.window.activate_action(f"win.{action}", variant)

    @staticmethod
    def _text(page) -> str:
        b = page.buffer
        return b.get_text(b.get_start_iter(), b.get_end_iter(), False)

    def s0_setup(self) -> None:
        w = self.w()
        self.page = w._current_page()
        self.target.write_text("# 标题\n\n中文内容 hello world\n\n```python\nprint(1)\n```\n", encoding="utf-8")
        w.open_file_paths([str(self.target)])
        self.at(0.4, self.s1_selection_stats)

    def s1_selection_stats(self) -> None:
        # Q1C：选区统计静默替换状态栏字符/词
        w = self.w()
        page = w._current_page()
        buf = page.buffer
        full_text = self._text(page)
        # 选中 "hello world"
        pos = full_text.index("hello world")
        buf.select_range(buf.get_iter_at_offset(pos), buf.get_iter_at_offset(pos + 11))
        label = w.stats_label.get_text()
        self.out["selection_chars_11"] = "字符 11" in label
        self.out["selection_words_2"] = "词 2" in label
        # 取消选区 → 恢复全文统计
        it = buf.get_iter_at_offset(0)
        buf.select_range(it, it)
        label2 = w.stats_label.get_text()
        self.out["no_selection_restores_full"] = f"字符 {len(full_text)}" in label2
        self.at(0.2, self.s2_lineops)

    def s2_lineops(self) -> None:
        # Q3C：增加行号 + 删除行首尾空格
        page = self.w()._current_page()
        page.buffer.set_text("  alpha  \n  beta  \n  gamma  ")
        self._fire("line-strip-lines")
        self.out["strip_lines"] = self._text(page) == "alpha\nbeta\ngamma"
        self._fire("line-add-line-numbers")
        self.out["add_line_numbers"] = self._text(page) == "1. alpha\n2. beta\n3. gamma"
        # 选区从第 2 行起编号（绝对行号 2）
        page.buffer.set_text("a\nb\nc\nd")
        s = page.buffer.get_start_iter()
        s.set_line(1)
        e = page.buffer.get_start_iter()
        e.set_line(3)
        page.buffer.select_range(s, e)
        self._fire("line-add-line-numbers")
        self.out["add_line_numbers_selection"] = self._text(page) == "a\n2. b\n3. c\nd"
        self.at(0.2, self.s3_fold_all)

    def s3_fold_all(self) -> None:
        # Q4A：一键折叠 / 展开（命令菜单动作 + 状态栏按钮）
        w = self.w()
        page = w._current_page()
        page.buffer.set_text("# 一级\n内容一\n\n## 二级\n内容二\n\n```python\nprint(1)\nprint(2)\n```\n")
        page.set_format("md")
        self.out["fold_actions_exist"] = (
            w.lookup_action("fold-all") is not None
            and w.lookup_action("unfold-all") is not None
        )
        full = self._text(page)
        self._fire("fold-all")
        folded_text = self._text(page)
        self.out["fold_all_shrinks_buffer"] = len(folded_text) < len(full)
        self.out["fold_all_snapshot_full"] = page.snapshot_text() == full
        self.out["fold_button_label_folded"] = w.fold_button.get_label() == "展开"
        w.fold_button.emit("clicked")  # 一键展开
        self.out["fold_button_expand_restores"] = self._text(page) == full
        self.out["fold_button_label_expanded"] = w.fold_button.get_label() == "折叠"
        self.at(0.2, self.s4_encoding)

    def s4_encoding(self) -> None:
        # Q2A：删除旧「复制为其它编码」，改为保存编码 + 换行属性，写盘生效
        w = self.w()
        page = w._current_page()
        menu = page._build_context_menu()
        labels = [
            menu.get_item_attribute_value(i, "label", None).get_string()
            for i in range(menu.get_n_items())
        ]
        self.out["old_copy_encoding_removed"] = "复制为其它编码" not in labels
        self.out["new_encoding_menu"] = "编码与换行" in labels
        self.out["old_action_removed"] = w.lookup_action("copy-as-encoding") is None

        page.buffer.set_text("中文编码测试\n第二行\n")
        doc_id = page.doc_id
        # UTF-16 + CRLF
        self._fire("doc-encoding", "utf-16")
        self._fire("doc-line-ending", "CRLF")
        self._fire("save-file")
        self.at(0.5, lambda: self.s5_encoding_check(doc_id))

    def s5_encoding_check(self, doc_id: str) -> None:
        w = self.w()
        spec = w._doc_encoding(doc_id)
        self.out["spec_utf16_crlf"] = (
            spec.charset == "UTF-16" and spec.bom and spec.line_ending == "CRLF"
        )
        data = self.target.read_bytes()
        self.out["disk_utf16_bom"] = data.startswith(b"\xff\xfe")
        # UTF-16LE 中 CRLF 字节为 \r\x00\n\x00，按 utf-16 解码后判 \r\n
        self.out["disk_crlf"] = "\r\n" in data.decode("utf-16")
        decoded, _ = doc_encoding.decode(data)
        self.out["disk_roundtrip_text"] = decoded == "中文编码测试\n第二行\n"
        # 切到 GBK + LF
        self._fire("doc-encoding", "gbk")
        self._fire("doc-line-ending", "LF")
        self._fire("save-file")
        self.at(0.5, self.s6_gbk_check)

    def s6_gbk_check(self) -> None:
        w = self.w()
        page = w._current_page()
        spec = w._doc_encoding(page.doc_id)
        self.out["spec_gbk_lf"] = spec.charset == "GBK" and spec.line_ending == "LF"
        data = self.target.read_bytes()
        self.out["disk_gbk_lf"] = b"\r\n" not in data and data == "中文编码测试\n第二行\n".encode("gbk")
        self.finish()


if __name__ == "__main__":
    Q1Q4Test().run()
