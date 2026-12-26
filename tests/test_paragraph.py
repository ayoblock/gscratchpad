"""行遮罩：line_dim_bounds（纯函数）单元测试。

语义：仅光标行保持清晰，其余所有行都遮罩——不按空行聚段、标题/代码块都不
再整块豁免。清晰区间恒为 (idx, idx + 1)；idx 越界钳制到首/末行，空文档 (0, 0)。
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "vendor"))
os.environ.setdefault(
    "GI_TYPELIB_PATH",
    os.pathsep.join(
        [str(PROJECT / "vendor" / "gir" / "local"), "/usr/lib/x86_64-linux-gnu/girepository-1.0"]
    ),
)

from scratchpad.editor import line_dim_bounds, paragraph_bounds  # noqa: E402


class LineDimBoundsTest(unittest.TestCase):
    def test_adjacent_nonblank_lines_are_separate(self):
        """核心回归：相邻多行不再被识别为一段，彼此独立遮罩。"""
        lines = ["a1", "a2", "", "b1", "b2"]
        for idx in range(len(lines)):
            self.assertEqual(line_dim_bounds(lines, idx), (idx, idx + 1))

    def test_blank_line_is_own_line(self):
        lines = ["a", "", "b"]
        self.assertEqual(line_dim_bounds(lines, 1), (1, 2))

    def test_heading_line_not_whole_block(self):
        lines = ["前一段", "## 标题", "后一段"]
        self.assertEqual(line_dim_bounds(lines, 1), (1, 2))
        self.assertEqual(line_dim_bounds(lines, 0), (0, 1))
        self.assertEqual(line_dim_bounds(lines, 2), (2, 3))

    def test_fence_lines_not_whole_block(self):
        lines = [
            "intro",
            "```python",
            "print(1)",
            "print(2)",
            "```",
            "outro",
        ]
        for idx in range(len(lines)):
            self.assertEqual(line_dim_bounds(lines, idx), (idx, idx + 1))

    def test_tilde_fence(self):
        lines = ["~~~", "x", "~~~", "y"]
        self.assertEqual(line_dim_bounds(lines, 1), (1, 2))

    def test_clamp_out_of_range(self):
        lines = ["a", "", "b"]
        self.assertEqual(line_dim_bounds(lines, 99), (2, 3))
        self.assertEqual(line_dim_bounds(lines, -5), (0, 1))

    def test_empty_document(self):
        self.assertEqual(line_dim_bounds([], 0), (0, 0))

    def test_indented_lines_are_separate(self):
        lines = ["- 项 1", "  续行", "", "- 项 2"]
        self.assertEqual(line_dim_bounds(lines, 1), (1, 2))

    def test_legacy_name_alias(self):
        lines = ["x", "y"]
        self.assertIs(paragraph_bounds, line_dim_bounds)
        self.assertEqual(paragraph_bounds(lines, 0), (0, 1))


if __name__ == "__main__":
    unittest.main()
