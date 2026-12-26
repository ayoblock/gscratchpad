package io.github.gscratchpad.platform

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class EditorActionsTest {

    @Test
    fun 空查询返回全部动作且保持声明顺序() {
        val result = EditorActions.search("")
        assertEquals(EditorActions.all.size, result.size)
        assertEquals("new", result.first().id)
    }

    @Test
    fun 中文标签可检索() {
        assertEquals(listOf("outline"), EditorActions.search("大纲").map { it.id })
    }

    @Test
    fun 英文别名可检索() {
        assertTrue(EditorActions.search("save").map { it.id }.contains("saveAs"))
    }

    @Test
    fun 检索大小写不敏感() {
        assertEquals(EditorActions.search("OUTLINE").map { it.id }, EditorActions.search("outline").map { it.id })
    }

    @Test
    fun 多词为与关系() {
        val ids = EditorActions.search("视图 大纲").map { it.id }
        assertEquals(listOf("outline"), ids)
    }

    @Test
    fun 无命中返回空() {
        assertTrue(EditorActions.search("zzz").isEmpty())
    }

    @Test
    fun 每个动作id唯一() {
        assertEquals(EditorActions.all.size, EditorActions.all.map { it.id }.toSet().size)
    }

    @Test
    fun find按id取用() {
        assertEquals("预览", EditorActions.find("preview")?.label)
        assertNull(EditorActions.find("missing"))
    }

    @Test
    fun R54撤销重做不进命令面板() {
        val ids = EditorActions.all.map { it.id }
        assertTrue("undo 不应出现在命令面板（编辑栏承载）", !ids.contains("undo"))
        assertTrue("redo 不应出现在命令面板（编辑栏承载）", !ids.contains("redo"))
        listOf("copy", "cut", "paste", "selectAll").forEach {
            assertTrue("缺少动作 $it", ids.contains(it))
        }
    }

    @Test
    fun R58更多菜单三分组十一条目且顺序固定() {
        val groups = EditorActions.menuGroups()
        assertEquals(listOf("文档", "插入", "视图与设置"), groups.map { it.title })
        val flatIds = groups.flatMap { it.items }.map { it.id }
        assertEquals(
            listOf(
                "new", "save", "saveAs", "share", "cloudBackup",
                "image", "snippets",
                "split", "theme", "settings", "help",
            ),
            flatIds,
        )
    }

    @Test
    fun R58折叠三项降级不进更多菜单() {
        val ids = EditorActions.menuGroups().flatMap { it.items }.map { it.id }
        listOf("fold", "foldAll", "unfoldAll").forEach {
            assertTrue("折叠动作 $it 不应进更多菜单（仅命令面板可达）", !ids.contains(it))
            assertTrue("折叠动作 $it 仍须在命令面板动作表", EditorActions.find(it) != null)
        }
    }

    @Test
    fun R58更多菜单条目均来自已声明动作且带显示名() {
        val declared = EditorActions.all.associateBy { it.id }
        EditorActions.menuGroups().forEach { group ->
            group.items.forEach { item ->
                assertTrue("菜单条目 ${item.id} 不在动作表", declared.containsKey(item.id))
                assertTrue("菜单条目 ${item.id} 缺显示名", !item.menu.isNullOrEmpty())
            }
        }
    }
}
