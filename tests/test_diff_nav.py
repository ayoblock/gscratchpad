"""compare_diff 差异导航纯逻辑单测（1.18.43）：hunk 提取 + 只看差异上下文过滤。"""

import unittest

from scratchpad.compare_diff import build_diff, extract_hunks, filter_rows_context


def _lines(*items):
    return "\n".join(items)


class TestExtractHunks(unittest.TestCase):
    def test_无差异为空(self):
        r = build_diff(_lines("a", "b"), _lines("a", "b"))
        self.assertEqual(extract_hunks(r.left), [])

    def test_空文本无差异(self):
        r = build_diff("", "")
        self.assertEqual(extract_hunks(r.left), [])

    def test_单块差异区间(self):
        r = build_diff(_lines("1", "2", "3"), _lines("1", "x", "3"))
        self.assertEqual(extract_hunks(r.left), [(1, 2)])

    def test_多块差异按行序排列(self):
        left = _lines("a", "b", "c", "d", "e", "f")
        right = _lines("a", "B", "c", "d", "E", "f")
        r = build_diff(left, right)
        self.assertEqual(extract_hunks(r.left), [(1, 2), (4, 5)])

    def test_插入块含占位行(self):
        # 左侧纯文本 3 行，右侧多两行 → 左侧占位 empty 也属于差异块
        r = build_diff(_lines("1", "2", "3"), _lines("1", "n1", "n2", "2", "3"))
        hunks = extract_hunks(r.left)
        self.assertEqual(len(hunks), 1)
        s, e = hunks[0]
        self.assertEqual(e - s, 2)
        self.assertTrue(all(r.left[i].kind == "empty" for i in range(s, e)))

    def test_删除块被识别(self):
        r = build_diff(_lines("1", "2", "3", "4"), _lines("1", "4"))
        hunks = extract_hunks(r.left)
        self.assertEqual(len(hunks), 1)
        self.assertEqual(hunks[0][1] - hunks[0][0], 2)  # 行 2、3 被删


class TestFilterRowsContext(unittest.TestCase):
    def test_无差异原样返回(self):
        r = build_diff(_lines("a", "b"), _lines("a", "b"))
        lft, rgt = filter_rows_context(r, 3)
        self.assertEqual([x.text for x in lft], ["a", "b"])
        self.assertEqual(len(lft), len(rgt))

    def test_保留上下文且两侧对齐(self):
        left = "\n".join(f"L{i}" for i in range(1, 21))
        right = "\n".join(
            ["L1", "L2", "R3a", "R3b"] + [f"L{i}" for i in range(4, 21)]
        )
        r = build_diff(left, right)
        lft, rgt = filter_rows_context(r, 3)
        self.assertEqual(len(lft), len(rgt))
        texts = [x.text for x in lft]
        # difflib 将右插两行判为 replace(L3→R3a,R3b)：块内 = L3(delete)+占位，
        # 保留区 = 块前 3 行 + 块 2 行 + 块后 3 行共 7 行
        self.assertEqual(texts, ["L1", "L2", "L3", "", "L4", "L5", "L6"])
        self.assertEqual([x.text for x in rgt], ["L1", "L2", "R3a", "R3b", "L4", "L5", "L6"])
        self.assertNotIn("L8", texts)

    def test_行号保持原始编号(self):
        left = "\n".join(f"L{i}" for i in range(1, 31))
        right = "\n".join(
            [f"L{i}" for i in range(1, 21)] + ["R21a", "R21b"] + [f"L{i}" for i in range(21, 31)]
        )
        r = build_diff(left, right)
        lft, _rgt = filter_rows_context(r, 3)
        nos = [x.line_no for x in lft if x.line_no is not None]
        # 文件不到尾：保留区 = 原始行号 18..20 + 占位×2 + 21..23
        self.assertEqual(min(nos), 18)
        self.assertEqual(max(nos), 23)

    def test_相邻块被合并(self):
        # 差异块间隔 4 行 > 2*3？→ 4 行间隔在 context=3 下会合并
        left = "\n".join(["a", "x1", "b", "c", "d", "e", "x2", "g"])
        right = "\n".join(["a", "y1", "b", "c", "d", "e", "y2", "g"])
        r = build_diff(left, right)
        lft, rgt = filter_rows_context(r, 3)
        self.assertEqual(len(lft), len(rgt))
        # 间隔 4 ≤ 2*3 → 两个块合并保留，中间 b..e 全部保留
        texts = [x.text for x in lft]
        self.assertEqual(texts, ["a", "x1", "b", "c", "d", "e", "x2", "g"])

    def test_远距块各自截断(self):
        n_fill = 20
        left = "\n".join(
            ["x1"] + [f"f{i}" for i in range(n_fill)] + ["x2"]
        )
        right = "\n".join(
            ["y1"] + [f"f{i}" for i in range(n_fill)] + ["y2"]
        )
        r = build_diff(left, right)
        lft, rgt = filter_rows_context(r, 3)
        self.assertEqual(len(lft), len(rgt))
        # 两块相距 20 > 6 → 各自保留 1+3 / 3+1 共 8 行
        self.assertEqual(len(lft), 8)
        self.assertEqual([x.text for x in lft][0], "x1")
        self.assertEqual([x.text for x in lft][-1], "x2")

    def test_空对空(self):
        r = build_diff("", "")
        lft, rgt = filter_rows_context(r, 3)
        self.assertEqual(lft, [])
        self.assertEqual(rgt, [])


if __name__ == "__main__":
    unittest.main()
