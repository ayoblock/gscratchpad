package io.github.gscratchpad.platform

/**
 * 命令面板的动作表（方案 §9.2「多标签 + 会话恢复 + 命令面板」）。
 *
 * 这里只描述动作元数据与检索规则，执行由界面层按 [EditorAction.id] 分发，
 * 因此可以被纯 JVM 单测覆盖，不依赖 Android 运行时。
 *
 * R58：同一张表同时是「更多」溢出菜单的唯一真源——[menu] 非空即进入菜单，
 * [menuGroup] 决定分组与组间顺序（按声明序首次出现），[menuOrder] 决定组内顺序；
 * 折叠三项（fold/foldAll/unfoldAll）按用户拍板降级为仅命令面板可达。
 */
data class EditorAction(
    val id: String,
    val label: String,
    /** 同义词与英文别名，供检索命中（空格分隔）。 */
    val keywords: String,
    val category: String,
    /** 「更多」溢出菜单显示名；null = 不进菜单（仅命令面板可达）。 */
    val menu: String? = null,
    /** 菜单分组名（仅 [menu] 非空时有效）。 */
    val menuGroup: String = "",
    /** 组内排序键，同组按此升序。 */
    val menuOrder: Int = 0,
)

/** 「更多」溢出菜单的一个分组（R58）。 */
data class EditorMenuGroup(
    val title: String,
    val items: List<EditorAction>,
)

object EditorActions {

    val all: List<EditorAction> = listOf(
        EditorAction("new", "新建文档", "new create 新建", "文件", menu = "新建文档", menuGroup = "文档", menuOrder = 0),
        EditorAction("openFile", "打开本地文件", "open saf 打开 导入文件", "文件"),
        EditorAction("save", "立即保存", "save flush 保存", "文件", menu = "保存", menuGroup = "文档", menuOrder = 1),
        EditorAction("saveAs", "另存为", "saveas export 另存 导出", "文件", menu = "另存为", menuGroup = "文档", menuOrder = 2),
        EditorAction("share", "分享当前文档", "share send 分享 发送", "文件", menu = "分享", menuGroup = "文档", menuOrder = 3),
        EditorAction("close", "关闭当前文档", "close 关闭", "文件"),
        EditorAction("docs", "切换文档（弹出列表）", "docs switch 切换文档 文档列表 上一篇 下一篇", "文件"),
        EditorAction("find", "查找", "find search 查找 搜索", "编辑"),
        EditorAction("replace", "替换", "replace 替换", "编辑"),
        EditorAction("copy", "复制选区", "copy 复制 拷贝", "编辑"),
        EditorAction("cut", "剪切选区", "cut 剪切", "编辑"),
        EditorAction("paste", "粘贴", "paste 粘贴", "编辑"),
        EditorAction("selectAll", "全选", "selectall 全选 选择全部", "编辑"),
        // R54：撤销/重做不再进命令面板（用户拍板）——固定入口是编辑栏最左两键，
        // 命令面板里搜「撤销」属于触屏用户够不着的地方，故从动作表移除。
        EditorAction("snippets", "插入片段", "snippet template 片段 模板", "编辑", menu = "插入片段", menuGroup = "插入", menuOrder = 1),
        // R58：折叠三项按用户拍板降级——不再进「更多」菜单，仅命令面板可达。
        EditorAction("fold", "折叠/展开光标所在块", "fold 折叠 展开", "视图"),
        EditorAction("foldAll", "全部折叠", "foldall 折叠全部", "视图"),
        EditorAction("unfoldAll", "全部展开", "unfold 展开全部", "视图"),
        EditorAction("outline", "文档大纲", "outline toc 大纲 目录", "视图"),
        EditorAction("preview", "预览", "preview 预览", "视图"),
        EditorAction("theme", "切换日间/夜间", "theme dark 主题 夜间 日间", "视图", menu = "日间 / 夜间", menuGroup = "视图与设置", menuOrder = 1),
        EditorAction("settings", "设置（字号/行高/折行）", "settings prefs 设置 偏好 字号", "视图", menu = "设置", menuGroup = "视图与设置", menuOrder = 2),
        EditorAction("split", "分屏预览", "split dual 分屏 双栏 并排", "视图", menu = "分屏预览", menuGroup = "视图与设置", menuOrder = 0),
        EditorAction("image", "插入图片", "image picture 图片 插图", "编辑", menu = "插入图片", menuGroup = "插入", menuOrder = 0),
        EditorAction("help", "快捷键帮助", "help keys 快捷键 帮助", "帮助", menu = "快捷键帮助", menuGroup = "视图与设置", menuOrder = 3),
        EditorAction("cloudBackup", "云备份", "cloud backup webdav 云 备份", "文件", menu = "云备份", menuGroup = "文档", menuOrder = 4),
    )

    private val byId: Map<String, EditorAction> = all.associateBy { it.id }

    fun find(id: String): EditorAction? = byId[id]

    /**
     * R58：「更多」溢出菜单的分组视图（Kotlin 侧唯一真源，供 EditorHost 下发）。
     * 组间顺序按声明序里各组的首次出现；组内按 [EditorAction.menuOrder] 升序。
     */
    fun menuGroups(): List<EditorMenuGroup> {
        val inMenu = all.filter { it.menu != null }
        return inMenu.map { it.menuGroup }.distinct().map { group ->
            EditorMenuGroup(group, inMenu.filter { it.menuGroup == group }.sortedBy { it.menuOrder })
        }
    }

    /**
     * 检索：query 按空格分词，所有词都要命中（label 或 keywords 或 category，大小写不敏感）；
     * 空串返回全部，顺序保持声明顺序（即常用动作在前）。
     */
    fun search(query: String): List<EditorAction> {
        val tokens = query.trim().lowercase().split(' ').filter { it.isNotEmpty() }
        if (tokens.isEmpty()) return all
        return all.filter { action ->
            val haystack = "${action.label} ${action.keywords} ${action.category}".lowercase()
            tokens.all { haystack.contains(it) }
        }
    }
}
