package io.github.gscratchpad.platform

/**
 * 标题索引：把 Markdown 标题解析为（行号、层级、文本）。
 *
 * 识别两类标题：
 * - ATX：`#{1,6} ` 行首井号（跳过围栏代码块内的 `#`）；
 * - Setext（R59）：段落文本下一行紧贴 `===`（h1）/ `---`（h2）下划线行，行号记段落起始行。
 *   按 CommonMark 语义判定：空行 / 列表 / 引用 / ATX 标题 / 围栏 / 分割线（`***`、`___`）/
 *   4 空格以上缩进之后的 `---` 是分割线而非 setext 下划线，不当作标题——
 *   与 markdown-it 的渲染语义保持一致，否则预览侧 h 序数会与编辑器侧错位。
 *
 * 编辑器侧 `outline()`（editor.js）使用同一规则，预览侧据此把「编辑器顶端行」
 * 映射为「第 n 个标题」，反之亦然（P2-2 双向同步）。
 */
object HeadingIndex {

    data class H(val line: Int, val level: Int, val text: String)

    private val heading = Regex("^(#{1,6})\\s+(.*)$")
    private val fence = Regex("^\\s*(```|~~~)")
    private val setextEq = Regex("^\\s*=+\\s*$")
    private val setextDash = Regex("^\\s*-+\\s*$")
    private val listMark = Regex("^\\s*(-|\\*|\\d+\\.)\\s")
    private val thematicBreak = Regex("^\\s*(\\*\\s*){3,}$|^\\s*(_\\s*){3,}$")

    fun parse(markdown: String, limit: Int = 500): List<H> {
        val out = ArrayList<H>()
        val lines = markdown.lineSequence().toList()
        var inFence = false
        var fenceMark = ""
        // setext 判定状态：段落起始行（0 基）与「上一行是段落文本」标志
        var paraStart = -1
        var paraPlain = false
        lines.forEachIndexed { idx, raw ->
            val line = raw.trimEnd()
            val f = fence.find(line)
            if (f != null) {
                if (!inFence) {
                    inFence = true
                    fenceMark = f.groupValues[1]
                } else if (line.trimStart().startsWith(fenceMark)) {
                    inFence = false
                }
                paraPlain = false
                return@forEachIndexed
            }
            if (inFence) {
                paraPlain = false
                return@forEachIndexed
            }
            val m = heading.find(line)
            if (m != null) {
                if (out.size < limit) {
                    out.add(H(idx + 1, m.groupValues[1].length, m.groupValues[2].trim()))
                }
                paraPlain = false
                return@forEachIndexed
            }
            val trimmed = line.trim()
            if (trimmed.isEmpty() || thematicBreak.matches(line)) {
                paraPlain = false
                return@forEachIndexed
            }
            if (setextEq.matches(line) && paraPlain) {
                if (out.size < limit) {
                    out.add(H(paraStart + 1, 1, lines[paraStart].trim().trimEnd()))
                }
                paraPlain = false
                return@forEachIndexed
            }
            if (setextDash.matches(line) && paraPlain) {
                if (out.size < limit) {
                    out.add(H(paraStart + 1, 2, lines[paraStart].trim().trimEnd()))
                }
                paraPlain = false
                return@forEachIndexed
            }
            // 列表 / 引用 / 4 空格以上缩进（代码块）不是段落文本，其后的 --- 是分割线
            if (listMark.containsMatchIn(line) || trimmed.startsWith(">") ||
                raw.startsWith("    ") || raw.startsWith("\t")
            ) {
                paraPlain = false
                return@forEachIndexed
            }
            if (!paraPlain) paraStart = idx
            paraPlain = true
        }
        return out
    }

    /** 顶端行 → 命中的标题下标（最后一个 startLine ≤ line 的标题）；无命中返回 -1。 */
    fun indexForLine(headings: List<H>, line: Int): Int {
        var idx = -1
        for (i in headings.indices) {
            if (headings[i].line <= line) idx = i else break
        }
        return idx
    }
}
