package io.github.gscratchpad.platform

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * R59：HeadingIndex 标题索引（setext 补齐 + 同步映射前提）。
 * 与 editor.js outline() 同规则；与 markdown-it 渲染语义对齐，否则预览 h 序数错位。
 */
class HeadingIndexTest {

    @Test
    fun `ATX 基本解析`() {
        val hs = HeadingIndex.parse("# 一\n## 二\n正文\n### 三")
        assertEquals(listOf(1, 2, 4), hs.map { it.line })
        assertEquals(listOf(1, 2, 3), hs.map { it.level })
        assertEquals(listOf("一", "二", "三"), hs.map { it.text })
    }

    @Test
    fun `围栏代码块内的井号不当作标题`() {
        val md = "# 标题\n```\n# 不是标题\n~~~\n# 也不是\n```\n## 结束"
        val hs = HeadingIndex.parse(md)
        // 单个 ``` 打开围栏后，~~~ 只是代码内容，直到闭合 ``` 为止
        assertEquals(listOf(1, 7), hs.map { it.line })
    }

    @Test
    fun `setext 等号下划线为一级标题`() {
        val hs = HeadingIndex.parse("大标题\n======\n正文")
        assertEquals(1, hs.size)
        assertEquals(1, hs[0].line)
        assertEquals(1, hs[0].level)
        assertEquals("大标题", hs[0].text)
    }

    @Test
    fun `setext 短横下划线为二级标题`() {
        val hs = HeadingIndex.parse("小标题\n---\n正文")
        assertEquals(1, hs.size)
        assertEquals(1, hs[0].line)
        assertEquals(2, hs[0].level)
        assertEquals("小标题", hs[0].text)
    }

    @Test
    fun `多行段落的 setext 记段落起始行`() {
        val hs = HeadingIndex.parse("第一行\n第二行\n======\n正文")
        assertEquals(listOf(1), hs.map { it.line })
    }

    @Test
    fun `空行后的短横是分割线不是 setext`() {
        val hs = HeadingIndex.parse("上一段\n\n---\n\n下一段")
        assertTrue(hs.isEmpty())
    }

    @Test
    fun `空行后的等号不构成标题`() {
        val hs = HeadingIndex.parse("上一段\n\n======\n")
        assertTrue(hs.isEmpty())
    }

    @Test
    fun `标题行后的等号是普通段落`() {
        val hs = HeadingIndex.parse("# 标题\n======")
        assertEquals(listOf(1), hs.map { it.line })
        assertEquals(1, hs[0].level)
    }

    @Test
    fun `列表行之后的短横是分割线`() {
        val hs = HeadingIndex.parse("- 条目\n---\n正文")
        assertTrue(hs.isEmpty())
    }

    @Test
    fun `星号分割线不构成 setext`() {
        val hs = HeadingIndex.parse("段落\n***\n继续")
        assertTrue(hs.isEmpty())
    }

    @Test
    fun `ATX 与 setext 混排序数连续`() {
        val md = "# A\n\n文本甲\n===\n\n## B\n\n- 列表\n\n---\n\n文本乙\n---\n\n### C"
        val hs = HeadingIndex.parse(md)
        // A(1) 文本甲(3) B(6) 文本乙(12) C(15)——与 markdown-it 渲染出的 h1..h6 DOM 顺序一致；
        // 列表后的 --- 与空行后的 --- 都是分割线，不算标题
        assertEquals(listOf(1, 3, 6, 12, 15), hs.map { it.line })
        assertEquals(listOf(1, 1, 2, 2, 3), hs.map { it.level })
    }

    @Test
    fun `indexForLine 命中最后一个不超过目标行的标题`() {
        val hs = HeadingIndex.parse("# A\nx\n## B\ny\n### C")
        assertEquals(listOf(1, 3, 5), hs.map { it.line })
        assertEquals(0, HeadingIndex.indexForLine(hs, 1))
        assertEquals(0, HeadingIndex.indexForLine(hs, 2))
        assertEquals(1, HeadingIndex.indexForLine(hs, 3))
        assertEquals(1, HeadingIndex.indexForLine(hs, 4))
        assertEquals(2, HeadingIndex.indexForLine(hs, 5))
        assertEquals(-1, HeadingIndex.indexForLine(hs, 0))
        assertEquals(-1, HeadingIndex.indexForLine(emptyList(), 5))
    }

    @Test
    fun `无标题文档返回空表（触发比例对齐兜底）`() {
        val hs = HeadingIndex.parse("纯段落一\n\n纯段落二\n\n---\n\n纯段落三")
        assertTrue(hs.isEmpty())
    }

    @Test
    fun `limit 截断不再新增`() {
        val md = (1..600).joinToString("\n") { "# 标题$it" }
        assertEquals(500, HeadingIndex.parse(md).size)
        assertEquals(3, HeadingIndex.parse(md, limit = 3).size)
    }
}
