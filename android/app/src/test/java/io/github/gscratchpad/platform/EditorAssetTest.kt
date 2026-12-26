package io.github.gscratchpad.platform

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * R54：锁住 esbuild 产物里的编辑栏（Obsidian 同款）、选区操作条与桥方法。
 * 编辑器 UI 全部在 WebView 页内，Compose 仪器测试看不到这些控件，只能对产物做断言。
 */
class EditorAssetTest {

    private fun assetHtml(): String {
        val candidates = listOf(
            File("src/main/assets/editor/index.html"),
            File("app/src/main/assets/editor/index.html"),
        )
        val file = candidates.firstOrNull { it.exists() }
            ?: throw AssertionError("未找到 assets/editor/index.html（cwd=${System.getProperty("user.dir")}）")
        return file.readText()
    }

    @Test
    fun 编辑栏十六个按钮齐全() {
        val html = assetHtml()
        assertTrue("缺少编辑栏容器", html.contains("id=\"toolbar\""))
        listOf(
            "undo", "redo", "h1", "h2", "h3", "bold", "italic", "strike", "hl",
            "icode", "quote", "ul", "ol", "task", "link", "cblock",
        ).forEach {
            assertTrue("缺少编辑栏按钮 $it", html.contains("data-tb=\"$it\""))
        }
    }

    @Test
    fun 选区操作条四按钮且不含撤销重做() {
        val html = assetHtml()
        assertTrue("缺少选区操作条容器", html.contains("id=\"selbar\""))
        listOf("copy", "cut", "paste", "selectAll").forEach {
            assertTrue("缺少选区操作条按钮 $it", html.contains("data-sel=\"$it\""))
        }
        assertFalse("撤销不应在选区操作条（已移入编辑栏）", html.contains("data-sel=\"undo\""))
        assertFalse("重做不应在选区操作条（已移入编辑栏）", html.contains("data-sel=\"redo\""))
    }

    @Test
    fun 长按手柄与系统选择禁用已入包() {
        val html = assetHtml()
        assertTrue("缺少自绘手柄", html.contains("id=\"handle-a\"") && html.contains("id=\"handle-b\""))
        assertTrue("未禁用系统文本选择", html.contains("user-select:none") || html.contains("user-select: none"))
        // minify 会混淆内部函数名，只能断言保留标识：触摸监听与 window 桥属性
        assertTrue("缺少长按触摸监听", html.contains("touchstart"))
        assertTrue("缺少编辑栏动作桥", html.contains("toolbarAct"))
    }

    @Test
    fun 选区与撤销桥方法已入包() {
        val html = assetHtml()
        listOf(
            "NativeEditor.selection",
            "NativeEditor.setSelection",
            "NativeEditor.restoreCursor",
            "NativeEditor.undo",
            "NativeEditor.redo",
            "NativeEditor.toolbarAct",
            "NativeEditor.copySelection",
            "NativeEditor.cutSelection",
            "NativeEditor.pasteSelection",
            "NativeEditor.selfCheckEdit",
        ).forEach { assertTrue("缺少桥方法 $it", html.contains(it)) }
    }

    @Test
    fun 光标记忆与浮栏美化已入包() {
        val html = assetHtml()
        // R56：restoreCursor 须钳制越界偏移并恢复滚动偏移
        assertTrue("restoreCursor 缺少越界钳制", html.contains("Math.min"))
        assertTrue("restoreCursor 缺少滚动恢复", html.contains("scrollDOM.scrollTop"))
        // selectionInfo 须回传滚动偏移供宿主归档
        assertTrue("selectionInfo 未回传 scroll", html.contains("scrollTop"))
        // R56：浮栏美化——隐藏滚动条 + 按压动效 + 撤销/重做点亮
        assertTrue("编辑栏未隐藏滚动条", html.contains("::-webkit-scrollbar"))
        assertTrue("缺少按压动效", html.contains("transform:scale") || html.contains("transform: scale"))
    }

    @Test
    fun 文档装载不进入撤销历史() {
        assertTrue("setDoc 必须标注 addToHistory=false", assetHtml().contains("addToHistory"))
    }

    @Test
    fun R58更多菜单由Kotlin下发且模板不再硬编码() {
        val html = assetHtml()
        assertTrue("缺少溢出菜单容器", html.contains("id=\"moremenu\""))
        assertTrue("缺少菜单下发桥 setMoreMenu", html.contains("setMoreMenu"))
        assertTrue("缺少分组渲染样式 menu-group", html.contains("menu-group"))
        // 模板里不应再有硬编码条目按钮（旧版 14 项）；动态渲染由 dataset.more 驱动，
        // selfCheck 的选择器字符串含 data-more="fold"，故只断言「不存在硬编码 <button data-more=」
        assertFalse("模板仍硬编码旧菜单条目按钮", html.contains("<button data-more="))
    }

    @Test
    fun R59滚动事件推送与比例定位已入包() {
        val html = assetHtml()
        // 滚动事件推送：scroller scroll 监听 + 桥回传 {line, lines}
        assertTrue("缺少滚动事件监听", html.contains("addEventListener(\"scroll\"") || html.contains("addEventListener('scroll'"))
        assertTrue("缺少 onScrollInfo 桥调用", html.contains("onScrollInfo"))
        // 无标题兜底：按比例定位编辑器
        assertTrue("缺少 scrollToFraction", html.contains("scrollToFraction"))
        // 状态栏 Ln,Col 前置
        assertTrue("状态栏缺少 Ln 前缀", html.contains("Ln "))
        assertTrue("状态栏缺少 Col 前缀", html.contains("Col "))
    }

    @Test
    fun R59大纲支持setext标题() {
        val html = assetHtml()
        // minify 会混淆局部变量名，断言幸存的正则字面量（等号 / 短横下划线行）
        assertTrue("outline 缺少 setext 等号下划线识别", html.contains("/^\\s*=+\\s*$/"))
        assertTrue("outline 缺少 setext 短横下划线识别", html.contains("/^\\s*-+\\s*$/"))
    }
}
