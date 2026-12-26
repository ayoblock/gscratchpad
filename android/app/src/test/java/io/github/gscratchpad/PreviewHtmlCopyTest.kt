package io.github.gscratchpad

import io.github.gscratchpad.platform.PreviewHtml
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * T2 代码块 Copy 按钮的 shell 产物断言（纯 JVM，不启 WebView）：
 * 锁定桥方法、DOM 注入、幂等前提（innerHTML 全量重建）、mermaid 跳过顺序与样式都在。
 */
class PreviewHtmlCopyTest {

    private val shell = PreviewHtml.buildShell(dark = false, needsMath = false, needsMermaid = true)

    @Test
    fun `导出桥方法 copyText 供 JS 调用剪贴板`() {
        // 桥对象在 PreviewHost.attach 里注册，这里锁定 shell 端 JS 确实调用了它
        assertTrue(shell.contains("window.gscratchpad.copyText"))
    }

    @Test
    fun `注入函数遍历 pre code 并复制 textContent`() {
        assertTrue(shell.contains("function addBlockButtons()"))
        assertTrue(shell.contains("querySelectorAll('#content pre')"))
        assertTrue(shell.contains("code.textContent"))
    }

    @Test
    fun `代码块有换行开关且切换 pre-wrap`() {
        assertTrue(shell.contains("wb.textContent = '换行'"))
        assertTrue(shell.contains("whiteSpace = on ? '' : 'pre-wrap'"))
        assertTrue(shell.contains("classList.toggle('gs-on'"))
    }

    @Test
    fun `引用块只有复制按钮且为纯文本`() {
        assertTrue(shell.contains("querySelectorAll('#content blockquote')"))
        assertTrue(shell.contains("gs-quotewrap"))
        assertTrue(shell.contains("复制引用"))
        assertFalse("引用块不提供换行按钮（blockquote 本身自动换行）",
            shell.contains("qwrap.appendChild(wb)"))
    }

    @Test
    fun `循环闭包逐块 IIFE 绑定避免全部指向最后一块`() {
        assertTrue(shell.contains("(function(pre){"))
        assertTrue(shell.contains(")(pres[i]);"))
        assertTrue(shell.contains(")(quotes[j]);"))
    }

    @Test
    fun `复制按钮有即时反馈与复制成功文案`() {
        assertTrue(shell.contains("已复制"))
        assertTrue(shell.contains("gs-copy"))
    }

    @Test
    fun `注入发生在 mermaid 渲染之后从而跳过 mermaid 块`() {
        val renderMermaidAt = shell.indexOf("renderMermaid();")
        val addBlockAt = shell.indexOf("addBlockButtons();")
        assertTrue(renderMermaidAt >= 0 && addBlockAt >= 0)
        assertTrue("addBlockButtons 必须在 renderMermaid 之后：mermaid 的 pre 已被换成 div", addBlockAt > renderMermaidAt)
    }

    @Test
    fun `每次渲染全量重建 innerHTML 保证按钮幂等不叠加`() {
        assertTrue(shell.contains("content.innerHTML = md ? md.render(source) : ''"))
    }

    @Test
    fun `按钮样式存在且含主题色与 right 定位`() {
        assertTrue(shell.contains(".gs-copy"))
        assertTrue(shell.contains("position:absolute"))
        assertFalse("按钮不得用 navigator.clipboard（无 WebChromeClient 不可靠）",
            shell.contains("navigator.clipboard"))
    }

    @Test
    fun `R39 按钮锚定不滚动wrapper而非滚动容器pre内`() {
        // 旧实现把 absolute 按钮挂在 pre（overflow:auto）内，横滚时按钮随代码跑进正文。
        assertTrue(shell.contains(".gs-codewrap { position:relative"))
        assertTrue(shell.contains("wrap.className = 'gs-codewrap'"))
        assertTrue(shell.contains("wrap.appendChild(row)"))
        assertFalse("pre 不得再作为 position:relative 的滚动锚点",
            shell.contains("pre { position:relative"))
    }

    @Test
    fun `按钮排与换行按下态样式存在`() {
        assertTrue(shell.contains(".gs-btnrow"))
        assertTrue(shell.contains(".gs-copy.gs-on"))
    }

    @Test
    fun `R59 滚动事件推送与比例定位已入壳`() {
        // scroll → rAF 节流 → 桥 onScroll({y, top, frac})，宿主侧不再轮询 currentScrollY
        assertTrue("缺少滚动事件监听", shell.contains("addEventListener('scroll'"))
        assertTrue("缺少 onScroll 桥调用", shell.contains("gscratchpad.onScroll("))
        assertTrue("缺少 frac 计算", shell.contains("gsScrollToFraction"))
        assertTrue("监听须为 passive", shell.contains("passive: true"))
    }
}
