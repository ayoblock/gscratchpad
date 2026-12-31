"""行操作扩展纯逻辑单测：增加行号、删除行首尾空格。"""

from __future__ import annotations

import unittest

from scratchpad import lineops


class LineOpsExtTest(unittest.TestCase):
    def test_registered(self):
        self.assertIn("add-line-numbers", lineops.LINE_OPS)
        self.assertIn("strip-lines", lineops.LINE_OPS)

    def test_add_line_numbers_full(self):
        lines = ["alpha", "", "gamma"]
        result, cursor = lineops.transform("add-line-numbers", lines, (0, 2))
        self.assertEqual(result, ["1. alpha", "2. ", "3. gamma"])
        self.assertEqual(cursor, 0)
        self.assertEqual(lines, ["alpha", "", "gamma"])  # 不修改入参

    def test_add_line_numbers_selection_uses_absolute_line_no(self):
        lines = ["a", "b", "c", "d", "e"]
        result, _ = lineops.transform("add-line-numbers", lines, (2, 3))
        self.assertEqual(result, ["a", "b", "3. c", "4. d", "e"])

    def test_strip_lines(self):
        lines = ["  a \t", "\t b  ", "  ", "c"]
        result, cursor = lineops.transform("strip-lines", lines, (0, 2))
        self.assertEqual(result, ["a", "b", "", "c"])
        self.assertEqual(cursor, 0)

    def test_strip_lines_selection_only(self):
        lines = ["  keep  ", "  trim  ", "  end  "]
        result, _ = lineops.transform("strip-lines", lines, (1, 1))
        self.assertEqual(result, ["  keep  ", "trim", "  end  "])


if __name__ == "__main__":
    unittest.main()
