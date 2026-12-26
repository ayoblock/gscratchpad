"""分屏滚动同步纯逻辑（不依赖 GTK，便于单测）。

桌面端 1.18.30：分屏（MODE_SPLIT）下源码 ↔ 预览双向滚动同步的
映射与防拉扯判定都收敛在本模块，editor.py / preview.py 只做接线。

锚点与映射
----------
- 标题锚点：`outline.parse_headings` / `parse_html_headings` 的结果
  （顺序与预览 DOM h1..h6 一致，ATX 与 Setext 都认）。
  编辑器侧由「视口顶端行号」反查标题序号；预览侧由 JS 直接报
  「顶端标题序号」，两侧以同一序号为锚（与 Android 端 ScrollSync 同构）。
- 比例兜底：文档没有任何标题时（纯段落 / 列表），改按滚动比例对齐。

防拉扯（抑制窗 + 落地回声）
--------------------------
程序性滚动（scroll_to_iter / scroll_to_heading / set_value）落地时，
对侧会收到一次「回声」滚动事件；若不抑制，回声又会把对面滚回去，
形成拉扯循环。本模块用「在途目标 + 落地清除」方案：

- 发起程序性滚动前，先 `arm(side, target)` 记下目标值并开启抑制窗口；
- 对侧滚动事件到达时若仍处于窗口内：值命中目标（容差内）→ 视为回声
  落地，清除抑制但不再同步本次事件；值未命中 → 丢弃（仍在窗口期）；
- 窗口到期（ECHO_SECONDS）自然失效，作为回声丢失时的兜底。

时间用 `time.monotonic()`，由调用方传入 now 便于测试注入。
"""

from __future__ import annotations

import bisect

# 程序性滚动的回声抑制上限（秒）。桌面端滚动延迟低，1 秒足够覆盖
# scroll_to_iter 的布局校验补滚与 WebKit scrollIntoView 的异步落地。
ECHO_SECONDS = 1.0

# 回声判定容差：像素（源码视口 value）与比例（预览 frac）各一份
PIXEL_EPS = 2.0
FRAC_EPS = 0.002


def heading_index_for_line(headings, line: int) -> int | None:
    """视口顶端 1 基行号 → 顶端标题序号（最后一个 line ≤ 目标行的标题）。

    目标行在首个标题之前（文档开头没有标题覆盖）返回 None，调用方按
    比例兜底或不作为。
    """
    best: int | None = None
    for heading in headings:
        if heading.line <= line:
            best = heading.index
        else:
            break
    return best


def heading_line_for_index(headings, index: int) -> int | None:
    """标题序号 → 源码 1 基行号；序号越界返回 None。"""
    if 0 <= index < len(headings):
        return headings[index].line
    return None


def editor_fraction(value: float, upper: float, page_size: float) -> float:
    """源码视口调整量 → 滚动比例 [0, 1]；无可滚动内容时 0。"""
    span = upper - page_size
    if span <= 0:
        return 0.0
    return min(1.0, max(0.0, value / span))


def preview_target_y(frac: float, scroll_height: float, inner_height: float) -> float:
    """滚动比例 → 预览目标 scrollY；由 JS 侧计算等价式，此处供测试对拍。"""
    span = scroll_height - inner_height
    if span <= 0:
        return 0.0
    return min(span, max(0.0, frac * span))


# ---------------------------------------------------------------- 连续映射（1.18.32）
#
# 1.18.30/31 的同步是「视口顶端越过下一条标题才整段 scrollIntoView」的离散
# 映射：段内滚动预览完全不动、跨段瞬间跳变（用户实测「跳动而不是滚动」），
# 且把锚点对齐到视口顶端，观感突兀。1.18.32 改为段内线性插值的连续映射：
#
#   位置 v ∈ [锚点i, 锚点i+1] 的段内进度 prog = (v-锚点i)/(锚点i+1-锚点i)
#   对侧目标 = 对侧锚点i + prog × (对侧锚点i+1 − 对侧锚点i)
#
# 两侧用同一套数学（编辑器侧锚点 = 标题行 yrange；预览侧锚点 = JS 缓存的
# 标题文档坐标），互为逆映射，滚动全程连续无跳变。

# 首锚点之前区段的约定序号（映射 [0, 首锚点] 区间）
SECTION_BEFORE_FIRST = -1


def section_progress(ys: list[float], v: float, max_scroll: float
                     ) -> tuple[int, float] | None:
    """滚动位置 v → (锚点序号, 段内进度)；ys 为升序锚点像素，空表返回 None。

    区段划分：[0, ys[0]] → (-1, prog)；[ys[i], ys[i+1]] → (i, prog)；
    末锚点之后 [ys[-1], max_scroll] → (len(ys)-1, prog)，进度按剩余
    可滚动距离归一（两侧同式）。v 先夹取到 [0, max_scroll]。
    """
    if not ys:
        return None
    span = max(0.0, max_scroll)
    v = min(span, max(0.0, v))
    if v < ys[0]:
        prog = v / ys[0] if ys[0] > 0 else 0.0
        return (SECTION_BEFORE_FIRST, prog)
    for i in range(len(ys) - 1):
        if v <= ys[i + 1]:
            seg = ys[i + 1] - ys[i]
            prog = (v - ys[i]) / seg if seg > 0 else 0.0
            return (i, prog)
    tail = max(1.0, span - ys[-1])
    prog = min(1.0, (v - ys[-1]) / tail)
    return (len(ys) - 1, prog)


def anchor_target(ys: list[float], idx: int, prog: float, max_scroll: float) -> float:
    """section_progress 的逆映射：(锚点序号, 进度) → 滚动位置像素。

    idx 越界按末锚点区段处理（两侧锚点数量不一致时兜底，进度不放大）。
    """
    if not ys:
        return 0.0
    span = max(0.0, max_scroll)
    prog = min(1.0, max(0.0, prog))
    if idx < SECTION_BEFORE_FIRST:
        idx = SECTION_BEFORE_FIRST
    if idx == SECTION_BEFORE_FIRST:
        return ys[0] * prog
    if idx >= len(ys) - 1:
        tail = max(1.0, span - ys[-1])
        return min(span, ys[-1] + prog * tail)
    seg = ys[idx + 1] - ys[idx]
    return ys[idx] + prog * seg


class EchoSuppress:
    """单侧回声抑制：程序性滚动的在途目标 + 落地清除 + 时间窗兜底。

    side 语义：一类实例管一个方向。发起程序性滚动前 `arm(target)`；
    该侧随后的滚动事件先过 `hit(value)` —— 返回 True 表示「这是回声，
    丢弃本次事件」（命中目标时顺带解除抑制），返回 False 表示可正常同步。
    """

    def __init__(self) -> None:
        self._until = 0.0
        self._target: float | None = None
        # True = 目标是滚动比例（预览侧上报值），False = 像素 / 序数值
        self.frac = False

    def arm(self, target: float, now: float, *, frac: bool = False) -> None:
        """发起程序性滚动：记目标并开启 ECHO_SECONDS 抑制窗。

        frac=True 表示目标是滚动比例（预览侧），False 为像素值（源码侧）。
        """
        self._target = target
        self.frac = frac
        self._until = now + ECHO_SECONDS

    def active(self, now: float) -> bool:
        return now < self._until

    def hit(self, value: float, now: float) -> bool:
        """抑制窗内的滚动事件：命中目标 → 解除抑制并吞掉本次（落地回声）；
        未命中或窗口已过期 → 返回 False 放行。"""
        if not self.active(now):
            self._target = None
            return False
        tol = FRAC_EPS if self.frac else PIXEL_EPS
        if self._target is not None and abs(value - self._target) <= tol:
            self._until = 0.0
            self._target = None
        return True

    def clear(self) -> None:
        self._until = 0.0
        self._target = None
