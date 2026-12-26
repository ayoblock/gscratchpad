"""逐行对比纯逻辑单测（1.18.34）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scratchpad.compare_diff import build_diff, read_document_text, split_lines


class SplitLinesTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(split_lines(""), [])

    def test_trailing_newline(self):
        self.assertEqual(split_lines("a\nb\n"), ["a", "b"])

    def test_no_trailing_newline(self):
        self.assertEqual(split_lines("a\nb"), ["a", "b"])

    def test_crlf_and_cr(self):
        self.assertEqual(split_lines("a\r\nb\rc\n"), ["a", "b", "c"])


class BuildDiffTest(unittest.TestCase):
    def test_equal(self):
        r = build_diff("a\nb\n", "a\nb\n")
        self.assertEqual(r.added, 0)
        self.assertEqual(r.removed, 0)
        self.assertEqual(r.replaced, 0)
        self.assertEqual(len(r.left), len(r.right))
        self.assertTrue(all(x.kind == "equal" for x in r.left + r.right))
        self.assertEqual([x.line_no for x in r.left], [1, 2])

    def test_insert(self):
        r = build_diff("a\nc\n", "a\nb\nc\n")
        self.assertEqual(r.added, 1)
        self.assertEqual(r.removed, 0)
        self.assertEqual(r.left[1].kind, "empty")
        self.assertIsNone(r.left[1].line_no)
        self.assertEqual(r.right[1].text, "b")
        self.assertEqual(r.right[1].line_no, 2)
        self.assertEqual(len(r.left), len(r.right))

    def test_delete(self):
        r = build_diff("a\nb\nc\n", "a\nc\n")
        self.assertEqual(r.removed, 1)
        self.assertEqual(r.added, 0)
        self.assertEqual(r.left[1].text, "b")
        self.assertEqual(r.left[1].kind, "delete")
        self.assertEqual(r.right[1].kind, "empty")

    def test_replace_uneven(self):
        r = build_diff("a\nold1\nold2\nold3\nc\n", "a\nnew1\nc\n")
        self.assertEqual(r.replaced, 1)
        self.assertEqual(len(r.left), len(r.right))
        self.assertEqual([x.kind for x in r.left[1:4]], ["delete", "delete", "delete"])
        self.assertEqual([x.kind for x in r.right[1:4]], ["insert", "empty", "empty"])
        self.assertEqual(r.left[4].kind, "equal")
        self.assertEqual(r.right[4].kind, "equal")

    def test_empty_left(self):
        r = build_diff("", "x\ny")
        self.assertEqual(r.added, 2)
        self.assertEqual(r.removed, 0)
        self.assertEqual(len(r.left), len(r.right))
        self.assertTrue(all(x.kind == "empty" for x in r.left))

    def test_empty_both(self):
        r = build_diff("", "")
        self.assertEqual(len(r.left), 0)
        self.assertEqual(len(r.right), 0)
        self.assertIn("新增 0 行", r.summary)

    def test_summary(self):
        r = build_diff("a\nb\n", "a\nc\nd\n")
        self.assertIn("新增 2 行", r.summary)
        self.assertIn("删除 1 行", r.summary)
        self.assertIn("修改 1 处", r.summary)


class ReadDocumentTextTest(unittest.TestCase):
    def test_utf8_and_gb18030(self):
        with tempfile.TemporaryDirectory() as d:
            p1 = Path(d) / "u.md"
            p1.write_text("中文 UTF-8\n", encoding="utf-8")
            self.assertEqual(read_document_text(p1), "中文 UTF-8\n")
            p2 = Path(d) / "g.txt"
            p2.write_text("中文 GB18030\n", encoding="gb18030")
            self.assertEqual(read_document_text(p2), "中文 GB18030\n")


if __name__ == "__main__":
    unittest.main()
