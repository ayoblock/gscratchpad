"""lineops 纯逻辑单元测试（不依赖 GTK，任意解释器可跑）。

用法：PYTHONPATH=src /usr/bin/python3 -m unittest tests.test_lineops
"""

from __future__ import annotations

import random
import unittest

from scratchpad import lineops


class LineOpsTest(unittest.TestCase):
    def test_duplicate_span(self) -> None:
        self.assertEqual(
            lineops.duplicate_span(["a", "b", "c"], 1, 1),
            (["a", "b", "b", "c"], 1),
        )
        self.assertEqual(
            lineops.duplicate_span(["a", "b", "c"], 0, 1),
            (["a", "b", "a", "b", "c"], 0),
        )
        self.assertEqual(lineops.duplicate_span([""], 0, 0), (["", ""], 0))

    def test_delete_span(self) -> None:
        self.assertEqual(lineops.delete_span(["a", "b", "c"], 1, 1), (["a", "c"], 1))
        self.assertEqual(lineops.delete_span(["a", "b", "c"], 0, 2), ([""], 0))
        self.assertEqual(lineops.delete_span(["a", "b"], 2, 2), (["a", "b"], 1))

    def test_move_up(self) -> None:
        self.assertEqual(lineops.move_up(["a", "b", "c"], 1, 1), (["b", "a", "c"], 0))
        self.assertEqual(lineops.move_up(["a", "b", "c", "d"], 2, 3), (["a", "c", "d", "b"], 1))
        self.assertIsNone(lineops.move_up(["a", "b"], 0, 0))

    def test_move_down(self) -> None:
        self.assertEqual(lineops.move_down(["a", "b", "c"], 1, 1), (["a", "c", "b"], 2))
        self.assertEqual(lineops.move_down(["a", "b", "c", "d"], 0, 1), (["c", "a", "b", "d"], 1))
        self.assertIsNone(lineops.move_down(["a", "b"], 1, 1))

    def test_split_line(self) -> None:
        self.assertEqual(lineops.split_line(["abc", "d"], 0, 1), (["a", "bc", "d"], 1))
        self.assertEqual(lineops.split_line(["abc"], 0, 0), (["", "abc"], 1))
        self.assertEqual(lineops.split_line(["abc"], 0, 3), (["abc", ""], 1))
        self.assertEqual(lineops.split_line(["abc"], 0, 99), (["abc", ""], 1))

    def test_join_lines(self) -> None:
        self.assertEqual(lineops.join_lines(["  a  ", "  b  ", "c"], 0, 1), (["a b", "c"], 0))
        self.assertEqual(lineops.join_lines(["a", "", "  ", "b"], 0, 3), (["a b"], 0))
        self.assertEqual(lineops.join_lines(["a", "b"], 0, 0), (["a b"], 0))
        self.assertIsNone(lineops.join_lines(["a"], 0, 0))

    def test_insert_blank(self) -> None:
        self.assertEqual(lineops.insert_blank(["a", "b"], 1, "above"), (["a", "", "b"], 1))
        self.assertEqual(lineops.insert_blank(["a", "b"], 0, "below"), (["a", "", "b"], 1))

    def test_dedup_lines(self) -> None:
        self.assertEqual(lineops.dedup_lines(["x", "y", "x", "z", "y"]), ["x", "y", "z"])
        self.assertEqual(lineops.dedup_lines(["甲", " 甲 ", "甲"]), ["甲", " 甲 "])
        self.assertEqual(lineops.dedup_lines([]), [])

    def test_remove_blank_lines(self) -> None:
        self.assertEqual(lineops.remove_blank_lines(["a", "", "  \t ", "b"]), ["a", "b"])
        self.assertEqual(lineops.remove_blank_lines(["", "   "]), [""])

    def test_sort_case(self) -> None:
        lines = ["b", "A", "a", "B"]
        self.assertEqual(lineops.sort_lines(lines, "case-asc"), ["A", "B", "a", "b"])
        self.assertEqual(lineops.sort_lines(lines, "case-desc"), ["b", "a", "B", "A"])
        self.assertEqual(lineops.sort_lines(lines, "icase-asc"), ["A", "a", "b", "B"])
        self.assertEqual(lineops.sort_lines(lines, "icase-desc"), ["b", "B", "A", "a"])
        self.assertEqual(lines, ["b", "A", "a", "B"])

    def test_sort_length(self) -> None:
        lines = ["ccc", "a", "bb", "dd"]
        self.assertEqual(lineops.sort_lines(lines, "length-asc"), ["a", "bb", "dd", "ccc"])
        self.assertEqual(lineops.sort_lines(lines, "length-desc"), ["ccc", "bb", "dd", "a"])
        self.assertEqual(lineops.sort_lines(["中文", "abc", "😀"], "length-asc"), ["😀", "中文", "abc"])

    def test_sort_random(self) -> None:
        lines = ["a", "b", "c", "d"]
        out = lineops.sort_lines(lines, "random", rng=random.Random(7))
        self.assertEqual(sorted(out), lines)
        self.assertEqual(out, lineops.sort_lines(lines, "random", rng=random.Random(7)))
        self.assertEqual(lineops.sort_lines(lines, "bogus"), lines)

    def test_transform_local_span(self) -> None:
        lines = ["head", "b", "a", "b", "tail"]
        self.assertEqual(
            lineops.transform("sort", lines, (1, 3), arg="case-asc"),
            (["head", "a", "b", "b", "tail"], 1),
        )
        self.assertEqual(
            lineops.transform("dedup", lines, (1, 3)),
            (["head", "b", "a", "tail"], 1),
        )
        self.assertEqual(
            lineops.transform("blank", ["h", "x", "", "y", "t"], (1, 3)),
            (["h", "x", "y", "t"], 1),
        )
        self.assertIsNone(lineops.transform("bogus", lines, (0, 0)))
        self.assertEqual(lineops.transform("duplicate", lines, (0, 99))[0][-1], "tail")


if __name__ == "__main__":
    unittest.main()
