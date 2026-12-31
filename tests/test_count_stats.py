"""状态栏字符/词统计纯函数单测（选区统计复用同一口径）。"""

from __future__ import annotations

import unittest

from scratchpad.editor import count_stats


class CountStatsTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(count_stats(""), (0, 0))

    def test_cjk_and_latin_mixed(self):
        # 沿用既有 editor.stats 口径：CJK 作分隔符，仅按空白拉丁分词
        chars, words = count_stats("中文词 hello world")
        self.assertEqual(chars, len("中文词 hello world"))
        self.assertEqual(words, 2)

    def test_cjk_only(self):
        self.assertEqual(count_stats("中文标题"), (4, 0))

    def test_selection_subset(self):
        full = "开头\n中文内容 hello\n结尾"
        sel = "中文内容 hello"
        self.assertEqual(count_stats(sel), (len(sel), 1))
        self.assertNotEqual(count_stats(sel), count_stats(full))


if __name__ == "__main__":
    unittest.main()
