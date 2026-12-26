"""分屏滚动同步纯逻辑单元测试（1.18.30，不需要 GUI）。

覆盖：标题行↔序号映射、比例换算、回声抑制窗的落地清除与超时兜底。
接线层（editor.py / preview.py）由 GUI 冒烟验证。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "vendor"))

from scratchpad import scrollsync as ss  # noqa: E402
from scratchpad.outline import Heading, parse_headings  # noqa: E402


def _hs(lines: list[int]) -> list[Heading]:
    return [Heading(index=i, level=1, text=f"h{i}", line=ln)
            for i, ln in enumerate(lines)]


class HeadingMappingTestCase(unittest.TestCase):
    def test_index_for_line_命中最后一个不超过目标行的标题(self):
        hs = _hs([1, 4, 9])
        self.assertEqual(ss.heading_index_for_line(hs, 1), 0)
        self.assertEqual(ss.heading_index_for_line(hs, 4), 1)
        self.assertEqual(ss.heading_index_for_line(hs, 8), 1)
        self.assertEqual(ss.heading_index_for_line(hs, 9), 2)
        self.assertEqual(ss.heading_index_for_line(hs, 999), 2)

    def test_index_for_line_首标题之前返回None(self):
        self.assertIsNone(ss.heading_index_for_line(_hs([5, 10]), 3))
        self.assertIsNone(ss.heading_index_for_line([], 1))

    def test_line_for_index_越界返回None(self):
        hs = _hs([2, 7])
        self.assertEqual(ss.heading_line_for_index(hs, 0), 2)
        self.assertEqual(ss.heading_line_for_index(hs, 1), 7)
        self.assertIsNone(ss.heading_line_for_index(hs, 2))
        self.assertIsNone(ss.heading_line_for_index(hs, -1))


class FractionTestCase(unittest.TestCase):
    def test_editor_fraction_钳制与零跨度(self):
        self.assertEqual(ss.editor_fraction(5, 100, 50), 0.1)
        self.assertEqual(ss.editor_fraction(-3, 100, 50), 0.0)
        self.assertEqual(ss.editor_fraction(80, 100, 50), 1.0)
        self.assertEqual(ss.editor_fraction(10, 50, 50), 0.0)  # 无可滚内容

    def test_preview_target_y_换算对拍(self):
        self.assertAlmostEqual(ss.preview_target_y(0.25, 1000, 200), 200)


class ContinuousMappingTestCase(unittest.TestCase):
    """1.18.32 连续插值映射：section_progress 与 anchor_target 互逆。"""

    YS = [100.0, 300.0, 700.0]
    SPAN = 1200.0

    def test_首锚点之前区段(self):
        idx, prog = ss.section_progress(self.YS, 50.0, self.SPAN)
        self.assertEqual(idx, ss.SECTION_BEFORE_FIRST)
        self.assertAlmostEqual(prog, 0.5)
        self.assertAlmostEqual(ss.anchor_target(self.YS, idx, prog, self.SPAN), 50.0)

    def test_段内进度线性(self):
        idx, prog = ss.section_progress(self.YS, 300.0 + 100.0, self.SPAN)
        self.assertEqual(idx, 1)  # [300,700) 区段
        self.assertAlmostEqual(prog, 0.25)
        self.assertAlmostEqual(ss.anchor_target(self.YS, idx, prog, self.SPAN), 400.0)

    def test_末锚点之后按剩余距离归一(self):
        idx, prog = ss.section_progress(self.YS, 900.0, self.SPAN)
        self.assertEqual(idx, 2)
        self.assertAlmostEqual(prog, (900.0 - 700.0) / (self.SPAN - 700.0))
        self.assertAlmostEqual(ss.anchor_target(self.YS, idx, prog, self.SPAN), 900.0)

    def test_全范围往返一致(self):
        for v in range(0, 1201, 7):
            pos = ss.section_progress(self.YS, float(v), self.SPAN)
            self.assertIsNotNone(pos)
            back = ss.anchor_target(self.YS, pos[0], pos[1], self.SPAN)
            self.assertAlmostEqual(back, float(v), delta=1e-6, msg=f"v={v}")

    def test_锚点重合与越界兜底(self):
        ys = [100.0, 100.0, 300.0]
        idx, prog = ss.section_progress(ys, 100.0, 400.0)
        self.assertEqual((idx, prog), (0, 0.0))  # 重合锚点：进度 0 不除零
        # idx 超过末锚点：按末锚点区段钳制
        self.assertAlmostEqual(
            ss.anchor_target(self.YS, 99, 1.0, self.SPAN), self.SPAN)
        self.assertAlmostEqual(ss.anchor_target([], 0, 0.5, 100.0), 0.0)
        self.assertIsNone(ss.section_progress([], 10.0, 100.0))

    def test_钳制(self):
        idx, prog = ss.section_progress(self.YS, -5.0, self.SPAN)
        self.assertEqual((idx, round(prog, 6)), (ss.SECTION_BEFORE_FIRST, 0.0))
        idx, prog = ss.section_progress(self.YS, 9999.0, self.SPAN)
        self.assertEqual(idx, 2)
        self.assertEqual(prog, 1.0)
        self.assertEqual(ss.preview_target_y(0.5, 100, 200), 0.0)
        self.assertAlmostEqual(ss.preview_target_y(1.0, 1000, 200), 800)


class EchoSuppressTestCase(unittest.TestCase):
    def test_落地回声命中目标即解除(self):
        e = ss.EchoSuppress()
        e.arm(120.0, now=10.0)
        self.assertTrue(e.active(10.5))
        # 未命中目标：吞掉且保持抑制
        self.assertTrue(e.hit(30.0, now=10.6))
        self.assertTrue(e.active(10.7))
        # 命中目标（±2px）：吞掉本次并解除抑制
        self.assertTrue(e.hit(121.0, now=10.8))
        self.assertFalse(e.active(10.9))
        # 解除后的事件放行（用户继续滚动）
        self.assertFalse(e.hit(200.0, now=11.0))

    def test_窗口过期自然放行(self):
        e = ss.EchoSuppress()
        e.arm(50.0, now=0.0)
        self.assertTrue(e.hit(10.0, now=0.5))
        self.assertFalse(e.hit(99.0, now=0.0 + ss.ECHO_SECONDS + 0.01))

    def test_frac目标的容差独立于像素(self):
        e = ss.EchoSuppress()
        e.arm(0.5, now=1.0, frac=True)
        # 0.003 < FRAC_EPS 命中
        self.assertTrue(e.hit(0.503, now=1.1))
        e2 = ss.EchoSuppress()
        e2.arm(0.5, now=1.0, frac=True)
        # 0.01 > FRAC_EPS：不命中，保持抑制
        self.assertTrue(e2.hit(0.51, now=1.1))
        self.assertTrue(e2.active(1.2))

    def test_clear(self):
        e = ss.EchoSuppress()
        e.arm(5.0, now=0.0)
        e.clear()
        self.assertFalse(e.hit(5.0, now=0.1))


class SetextParityTestCase(unittest.TestCase):
    """outline.parse_headings 与预览 DOM 顺序对齐的基本回归（setext 混排）。"""

    def test_混合标题序数连续(self):
        md = "# A\n\n段落甲\n===\n\n## B\n\n- 列表\n\n---\n\n段落乙\n---\n\n### C"
        hs = parse_headings(md)
        # A(1) 段落甲(3) B(6) 段落乙(12) C(15)——与 markdown-it 渲染 h1..h6 顺序一致；
        # 「- 列表」后的 --- 是分割线不是 setext（列表打断段落语义）
        self.assertEqual([h.line for h in hs], [1, 3, 6, 12, 15])
        self.assertEqual([h.level for h in hs], [1, 1, 2, 2, 3])


if __name__ == "__main__":
    unittest.main()
