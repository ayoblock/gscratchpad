"""goto.py 模糊匹配与数据源纯逻辑单测（1.18.44）。"""

import tempfile
import unittest
from pathlib import Path

from scratchpad.goto import (
    GotoItem,
    collect_dir_items,
    collect_doc_items,
    fuzzy_score,
    rank_items,
)


class TestFuzzyScore(unittest.TestCase):
    def test_空查询得零分(self):
        self.assertEqual(fuzzy_score("", "anything"), 0)

    def test_非子序列返回_none(self):
        self.assertIsNone(fuzzy_score("xyz", "hello.py"))

    def test_大小写不敏感(self):
        self.assertIsNotNone(fuzzy_score("MAIN", "src/main.py"))

    def test_词边界高于普通位置(self):
        self.assertGreater(
            fuzzy_score("main", "src/main.py"),
            fuzzy_score("main", "xmainx.py"),
        )

    def test_连续匹配高于分散匹配(self):
        self.assertGreater(
            fuzzy_score("abcd", "abcd.py"),
            fuzzy_score("abcd", "a_b_c_d.py"),
        )

    def test_前缀命中高于靠后命中(self):
        self.assertGreater(
            fuzzy_score("go", "goto.py"),
            fuzzy_score("go", "src/algo.py"),
        )


class TestRankItems(unittest.TestCase):
    def setUp(self):
        self.items = [
            GotoItem("README.md", "目录", "file", "/p/README.md"),
            GotoItem("src/main.py", "目录", "file", "/p/src/main.py"),
            GotoItem("测试笔记", "笔记库", "doc", "id-1"),
        ]

    def test_空查询返回原顺序(self):
        self.assertEqual([i.label for i in rank_items("", self.items)],
                         ["README.md", "src/main.py", "测试笔记"])

    def test_命中标签(self):
        self.assertEqual([i.label for i in rank_items("main", self.items)],
                         ["src/main.py"])

    def test_命中中文(self):
        self.assertEqual([i.label for i in rank_items("笔记", self.items)],
                         ["测试笔记"])

    def test_回退命中详情(self):
        got = rank_items("笔记库", self.items)
        self.assertEqual([i.label for i in got], ["测试笔记"])

    def test_limit生效(self):
        self.assertEqual(len(rank_items("", self.items, limit=2)), 2)

    def test_无命中为空(self):
        self.assertEqual(rank_items("zzz", self.items), [])


class TestCollect(unittest.TestCase):
    def test_collect_doc_items(self):
        class Doc:
            def __init__(self, id, title, fmt):
                self.id, self.title, self.format = id, title, fmt

        items = collect_doc_items([Doc("d1", "标题", "md"), Doc("d2", "", "txt")])
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].kind, "doc")
        self.assertEqual(items[0].target, "d1")
        self.assertEqual(items[1].label, "未命名")

    def test_collect_dir_items(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text("x = 1\n", encoding="utf-8")
            (root / "sub").mkdir()
            (root / "sub" / "b.md").write_text("# b\n", encoding="utf-8")
            (root / "skip.bin").write_bytes(b"\x00\x01")  # 非文本后缀
            items = collect_dir_items(root)
            labels = {i.label for i in items}
            self.assertEqual(labels, {"a.py", "sub/b.md"})
            self.assertTrue(all(i.kind == "file" for i in items))
            self.assertTrue(all(Path(i.target).is_absolute() for i in items))

    def test_不存在目录返回空(self):
        self.assertEqual(collect_dir_items(Path("/nonexistent/goto-dir-xyz")), [])


if __name__ == "__main__":
    unittest.main()
