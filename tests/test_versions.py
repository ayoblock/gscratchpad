"""versions.py 快照存储层单测：拍快照、SHA-256 去重、上限清理、列表与读取。"""

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("XDG_DATA_HOME", tempfile.mkdtemp(prefix="gs-ver-test-"))

from scratchpad import versions as v  # noqa: E402


class TestVersions(unittest.TestCase):
    def setUp(self):
        self.doc = "unittest-doc-1"

    def tearDown(self):
        v.remove_doc(self.doc)

    def test_快照写入文件名含时间与哈希(self):
        p = v.snapshot(self.doc, "hello", ext="md")
        self.assertIsNotNone(p)
        self.assertTrue(p.name.endswith(".md"))
        self.assertIn("-", p.stem)

    def test_内容相同去重(self):
        first = v.snapshot(self.doc, "same content", ext="txt")
        second = v.snapshot(self.doc, "same content", ext="txt")
        self.assertIsNone(second)
        self.assertTrue(first.exists())

    def test_列表倒序与读取(self):
        v.snapshot(self.doc, "v1", ext="txt")
        v.snapshot(self.doc, "v2", ext="txt")
        items = v.list_versions(self.doc)
        self.assertEqual(len(items), 2)
        self.assertEqual(v.read_version(items[0].path), "v2")  # 最新在前
        self.assertLess(items[1].size, 10)

    def test_每文档上限二十份(self):
        for i in range(25):
            v.snapshot(self.doc, f"content-{i}", ext="txt")
        items = v.list_versions(self.doc)
        self.assertEqual(len(items), v.VERSIONS_KEEP)
        # 最旧的 content-0..4 已被清掉
        contents = {v.read_version(it.path) for it in items}
        self.assertNotIn("content-0", contents)
        self.assertIn("content-24", contents)

    def test_删除文档连带清理快照(self):
        v.snapshot(self.doc, "x", ext="txt")
        self.assertTrue(v.list_versions(self.doc))
        v.remove_doc(self.doc)
        self.assertEqual(v.list_versions(self.doc), [])

    def test_sweep_missing_清孤儿目录(self):
        keep = "sweep-keep-doc"
        orphan = "sweep-orphan-doc"
        try:
            v.snapshot(keep, "a", ext="txt")
            v.snapshot(orphan, "b", ext="txt")
            removed = v.sweep_missing({keep})
            self.assertGreaterEqual(removed, 1)
            self.assertEqual(v.list_versions(orphan), [])
            self.assertTrue(v.list_versions(keep))
        finally:
            v.remove_doc(keep)

    def test_非法输入防护(self):
        self.assertIsNone(v.snapshot("../evil", "x", ext="txt"))
        self.assertIsNone(v.snapshot("", "x", ext="txt"))
        p = v.snapshot(self.doc, "y", ext="<script>")
        if p is not None:
            self.assertEqual(p.suffix, ".txt")


if __name__ == "__main__":
    unittest.main()
