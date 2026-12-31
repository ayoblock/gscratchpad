"""1.18.50 纯逻辑单测：代码注释 / 自用批注 / HEX 字节模型。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))

from scratchpad import annotations as ann_mod  # noqa: E402
from scratchpad import code_comment as cc  # noqa: E402
from scratchpad import hex_model as hm  # noqa: E402


class TestCodeComment(unittest.TestCase):
    def test_line_comment_add_and_remove(self):
        lines = ["def f():", "    return 1", "", "x = 2"]
        delims = ("#", None, None)
        out, _ = cc.toggle_comment(lines, 0, 3, delims)
        self.assertEqual(out, ["# def f():", "    # return 1", "", "# x = 2"])
        back, _ = cc.toggle_comment(out, 0, 3, delims)
        self.assertEqual(back, lines)

    def test_line_comment_when_all_already_commented(self):
        lines = ["# a", "  # b"]
        out, _ = cc.toggle_comment(lines, 0, 1, ("#", None, None))
        self.assertEqual(out, ["a", "  b"])

    def test_line_comment_partial_then_all(self):
        lines = ["# a", "b"]
        out, _ = cc.toggle_comment(lines, 0, 1, ("#", None, None))
        self.assertEqual(out, ["# a", "# b"])

    def test_block_comment_single_and_multi(self):
        lines = ["<div>", "hi", "</div>"]
        delims = (None, "<!--", "-->")
        out, _ = cc.toggle_comment(lines, 1, 1, delims)
        self.assertEqual(out, ["<div>", "<!-- hi -->", "</div>"])
        back, _ = cc.toggle_comment(out, 1, 1, delims)
        self.assertEqual(back, lines)

    def test_block_comment_multiline(self):
        lines = ["a", "b", "c"]
        delims = (None, "/*", "*/")
        out, _ = cc.toggle_comment(lines, 0, 2, delims)
        self.assertEqual(out[0], "/* a")
        self.assertEqual(out[2], "c */")
        back, _ = cc.toggle_comment(out, 0, 2, delims)
        self.assertEqual(back, lines)

    def test_no_delimiters_unchanged(self):
        lines = ["{}", '"a": 1']
        out, _ = cc.toggle_comment(lines, 0, 1, (None, None, None))
        self.assertEqual(out, lines)

    def test_fallback_delimiters(self):
        self.assertEqual(cc.delimiters_for_lang("python"), ("#", None, None))
        self.assertEqual(cc.delimiters_for_lang("html"), (None, "<!--", "-->"))
        self.assertEqual(cc.delimiters_for_lang("json"), (None, None, None))


class TestAnnotations(unittest.TestCase):
    def test_relocate_follows_anchor(self):
        # 原第 1 行 "beta" 前插入一行 → 漂移至第 2 行，靠 anchor 文本找回
        a = ann_mod.make("doc1", 1, "beta", "备注")
        lines = ["alpha", "inserted", "beta", "gamma"]
        out = ann_mod.relocate([a], lines)
        self.assertEqual(out[0].line, 2)

    def test_relocate_clamps_when_anchor_gone(self):
        a = ann_mod.make("doc1", 5, "gone", "备注")
        out = ann_mod.relocate([a], ["a", "b"])
        self.assertEqual(out[0].line, 1)

    def test_upsert_remove_drop_roundtrip(self):
        a = ann_mod.make("doc1", 0, "first", "one")
        raw = ann_mod.upsert(None, a)
        self.assertEqual(len(ann_mod.for_doc(raw, "doc1")), 1)
        b = ann_mod.make("doc1", 1, "second", "two")
        raw = ann_mod.upsert(raw, b)
        self.assertEqual(len(ann_mod.for_doc(raw, "doc1")), 2)
        b.text = "two-edited"
        raw = ann_mod.upsert(raw, b)
        self.assertEqual(ann_mod.for_doc(raw, "doc1")[1].text, "two-edited")
        raw = ann_mod.remove(raw, "doc1", a.id)
        self.assertEqual(len(ann_mod.for_doc(raw, "doc1")), 1)
        raw = ann_mod.drop_doc(raw, "doc1")
        self.assertEqual(ann_mod.for_doc(raw, "doc1"), [])

    def test_corrupt_json_safe(self):
        self.assertEqual(ann_mod.for_doc("{bad", "doc1"), [])
        self.assertEqual(ann_mod.for_doc("[]", "doc1"), [])


class TestHexModel(unittest.TestCase):
    def test_format_row_and_cell_mapping(self):
        data = bytes(range(32))
        rows = hm.format_rows(data)
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0].startswith("00000000  00 01 02"))
        self.assertIn("|", rows[0])
        self.assertEqual(hm.cell_to_byte(0, hm.HEX_START, len(data)), (0, "hex-hi"))
        self.assertEqual(hm.cell_to_byte(0, hm.HEX_START + 1, len(data)), (0, "hex-lo"))
        self.assertEqual(hm.cell_to_byte(0, hm.ASCII_START, len(data)), (0, "ascii"))
        self.assertIsNone(hm.cell_to_byte(2, 0, len(data)))
        self.assertIsNone(hm.cell_to_byte(1, hm.HEX_START, 16))  # 第 2 行无任何字节
        self.assertEqual(hm.byte_to_cell(17, "hex-lo"), (1, hm.HEX_START + 1 * 3 + 1))

    def test_set_nibble_and_ascii(self):
        data = bytearray(b"\x00\x41")
        self.assertTrue(hm.set_nibble(data, 0, "hex-hi", "F"))
        self.assertTrue(hm.set_nibble(data, 0, "hex-lo", "a"))
        self.assertEqual(data[0], 0xFA)
        self.assertTrue(hm.set_ascii(data, 1, "Z"))
        self.assertEqual(data[1], ord("Z"))
        self.assertFalse(hm.set_nibble(data, 0, "hex-hi", "G"))
        self.assertFalse(hm.set_ascii(data, 1, "\n"))
        self.assertFalse(hm.set_nibble(data, 9, "hex-hi", "1"))

    def test_write_back_with_backup(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sample.bin"
            p.write_bytes(b"HELLO")
            bak = hm.write_back(p, bytearray(b"WORLD"), backup=True)
            self.assertEqual(p.read_bytes(), b"WORLD")
            self.assertIsNotNone(bak)
            self.assertEqual(bak.read_bytes(), b"HELLO")
            self.assertFalse(p.with_name(p.name + ".hex.tmp").exists())


if __name__ == "__main__":
    unittest.main()
