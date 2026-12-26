package io.github.gscratchpad.platform

/**
 * 编辑器 ↔ 预览 滚动同步（P2-2，R59 事件化重构）。
 *
 * 两侧不在同一 WebView：以标题行号为中间量（[HeadingIndex]）；文档没有标题时退化为
 * 「编辑器顶行/总行数 ↔ 预览滚动高度」的比例对齐（缺口 2 兜底）。
 *
 * R59 起主驱动为事件推送（替代 600ms 轮询，缺口 3）：
 * - 编辑器侧 CM scroller `scroll` → rAF 节流 → 桥 `onScrollInfo(line, lines)` → [onEditorScrollEvent]；
 * - 预览侧 `window scroll` → rAF 节流 → 桥 `onScroll(y, top, frac)` → [onPreviewScrollEvent]。
 *   空闲时零开销（不再每 600ms 空转两次 evaluateJavascript）。
 *
 * 防拉扯（缺口 5，替代定长 900ms 窗）：程序性滚动（scrollToLine / scrollToHeading /
 * scrollToFraction）后记在途目标 + 抑制窗；对侧滚动事件报告了在途目标（「落地回声」）时
 * 立即解除抑制，收敛更快；900ms 仅作回声丢失（视口到底/顶滚不到位）时的上限。
 * 相等短路（lastEditorLine / lastPreviewIndex / frac EPS）保留，防「顶行↔标题」互相拉回。
 */
object ScrollSync {

    /** 预览滚动事件负载：y=scrollY；topIndex=顶端标题下标（无标题/无命中 -1）；frac=滚动比例 0..1。 */
    data class PreviewScroll(val y: Float, val topIndex: Int, val frac: Float)

    /** 由 MainActivity 在编辑器就绪 / 关闭时设置，避免持有已销毁的 WebView。 */
    @Volatile
    var editor: EditorHost? = null

    @Volatile
    var headings: List<HeadingIndex.H> = emptyList()

    private const val SUPPRESS_MS = 900L
    private const val FRAC_EPS = 0.01f

    private val lock = Any()
    private var preview: PreviewHost? = null

    // 最近一次推送的目标（相等即短路，防止互相拉回）
    private var lastEditorLine = -1
    private var lastPreviewIndex = -1
    private var lastEditorFrac = Float.NaN
    private var lastPreviewFrac = Float.NaN

    // 程序性滚动在途目标 + 抑制窗（落地回声命中即解除）
    private var pendingEditorLine = -1
    private var pendingEditorFrac = Float.NaN
    private var suppressEditorUntil = 0L
    private var pendingPreviewIndex = -1
    private var pendingPreviewFrac = Float.NaN
    private var suppressPreviewUntil = 0L

    fun attach(host: PreviewHost, markdown: String) {
        synchronized(lock) {
            // 同一预览宿主重复 attach（翻页/重绘）时保留上次位置，避免跳回顶部
            if (preview !== host) {
                preview = host
                headings = HeadingIndex.parse(markdown)
                resetCaches()
            } else {
                headings = HeadingIndex.parse(markdown)
            }
        }
        host.scrollListener = { info -> onPreviewScrollEvent(info) }
    }

    fun detach(host: PreviewHost) {
        synchronized(lock) { if (preview === host) preview = null }
        host.scrollListener = null
    }

    /** 缺口 1：分屏下编辑正文会增删标题，宿主在重渲染前调用刷新标题表，避免按旧表映射跳错章节。 */
    fun refreshHeadings(markdown: String) {
        synchronized(lock) { headings = HeadingIndex.parse(markdown) }
    }

    fun currentHeadings(): List<HeadingIndex.H> = synchronized(lock) { headings }

    private fun resetCaches() {
        lastEditorLine = -1
        lastPreviewIndex = -1
        lastEditorFrac = Float.NaN
        lastPreviewFrac = Float.NaN
        pendingEditorLine = -1
        pendingEditorFrac = Float.NaN
        pendingPreviewIndex = -1
        pendingPreviewFrac = Float.NaN
        suppressEditorUntil = 0L
        suppressPreviewUntil = 0L
    }

    /** 预览滚动事件（预览→编辑器方向的主驱动，rAF 节流后每帧至多一次）。 */
    fun onPreviewScrollEvent(info: PreviewScroll) {
        val now = android.os.SystemClock.elapsedRealtime()
        if (now < suppressPreviewUntil) {
            // 落地回声：预览滚到了程序性目标 → 确认落地并解除抑制（缺口 5）
            val landed = (info.topIndex >= 0 && info.topIndex == pendingPreviewIndex) ||
                (!pendingPreviewFrac.isNaN() && kotlin.math.abs(info.frac - pendingPreviewFrac) <= FRAC_EPS)
            if (!landed) return
            suppressPreviewUntil = 0L
            pendingPreviewIndex = -1
            pendingPreviewFrac = Float.NaN
            return
        }
        pendingPreviewIndex = -1
        pendingPreviewFrac = Float.NaN
        val ed = editor ?: return
        val hs = synchronized(lock) { headings }
        if (hs.isNotEmpty() && info.topIndex in 0 until hs.size) {
            val line = hs[info.topIndex].line
            if (line == lastEditorLine) return
            lastEditorLine = line
            lastPreviewIndex = info.topIndex
            suppressPreviewUntil = now + SUPPRESS_MS
            pendingEditorLine = line
            ed.scrollToLine(line)
        } else {
            // 无标题或顶端无命中：按滚动比例兜底对齐（缺口 2）
            if (kotlin.math.abs(info.frac - lastPreviewFrac) <= FRAC_EPS) return
            lastPreviewFrac = info.frac
            suppressPreviewUntil = now + SUPPRESS_MS
            pendingEditorFrac = info.frac
            ed.scrollToFraction(info.frac)
        }
    }

    /**
     * 编辑器滚动事件（编辑器→预览方向的主驱动）。
     * 宿主（MainActivity）须只在分屏且非同页预览时转发——同页预览下编辑器 WebView 隐藏，
     * 若推送会把预览拽回编辑器的旧位置（R20 同类缺陷）。
     */
    fun onEditorScrollEvent(line: Int, lines: Int) {
        val now = android.os.SystemClock.elapsedRealtime()
        if (now < suppressEditorUntil) {
            // 落地回声：编辑器滚到了程序性目标 → 确认落地并解除抑制（缺口 5）
            val landed = (pendingEditorLine > 0 && line == pendingEditorLine) ||
                (!pendingEditorFrac.isNaN() && lines > 1 && line > 0 &&
                    kotlin.math.abs((line - 1f) / (lines - 1f) - pendingEditorFrac) <= FRAC_EPS)
            if (!landed) return
            suppressEditorUntil = 0L
            pendingEditorLine = -1
            pendingEditorFrac = Float.NaN
            return
        }
        pendingEditorLine = -1
        pendingEditorFrac = Float.NaN
        val p = preview ?: return
        val hs = synchronized(lock) { headings }
        if (hs.isNotEmpty()) {
            val idx = HeadingIndex.indexForLine(hs, line)
            if (idx < 0 || idx == lastPreviewIndex) return
            val headingLine = hs[idx].line
            lastEditorLine = line
            lastPreviewIndex = idx
            // 顶端行就在该标题行下方几行内：视为已对齐，避免「顶行↔标题」互相拉扯导致向上漂移
            if (line - headingLine <= 3) return
            suppressEditorUntil = now + SUPPRESS_MS
            pendingPreviewIndex = idx
            p.scrollToHeading(idx)
        } else {
            // 无标题：按滚动比例兜底对齐（缺口 2）
            if (lines <= 1) return
            val frac = (line - 1).toFloat() / (lines - 1)
            if (kotlin.math.abs(frac - lastEditorFrac) <= FRAC_EPS) return
            lastEditorFrac = frac
            suppressEditorUntil = now + SUPPRESS_MS
            pendingPreviewFrac = frac
            p.scrollToFraction(frac)
        }
    }

    /**
     * 兼容旧轮询入口的初始对齐：同页预览 onReady 时调用一次，
     * 按编辑器当前顶端行把预览推到对应位置。
     */
    fun pullFromEditor() {
        val ed = editor ?: return
        ed.topLine { line ->
            ed.lineCount { lines ->
                onEditorScrollEvent(line, lines)
            }
        }
    }
}
