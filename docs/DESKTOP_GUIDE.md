# Gscratchpad 桌面版使用手册

> 本文是桌面 GTK 版（Ubuntu，Python + GTK4/libadwaita）的详细手册；概览与安装见根目录 [README](../README.md)。

## 功能总表

- **零操作持久化**：输入停止 300ms 后自动保存（防抖），SQLite WAL + 事务 + 恢复日志保证崩溃/断电安全
- **多标签页**：新建 / 重命名 / 关闭（不删除文档）/ 拖动排序，记住活动标签，重启完整恢复
- **多格式与代码高亮**：TXT / Markdown / HTML + XML / KML / JSON / PY / SH / CSS / JS / TS / YAML / TOML / C / CPP / RS / GO / JAVA / SQL / INI / CSV / TEX 共 22 种，可通过格式按钮切换；打开本机文件按扩展名自动判定格式，KML 单列格式但高亮复用 XML；源码视图按格式提供 GtkSourceView 5 语法高亮与对应折叠策略，代码类格式预览走 Pygments 整篇高亮；HTML 文档预览原文载入（相对资源按文件目录解析）
- **行号与源码折叠**：行号常显（左对齐、紧贴折叠箭头，间距恒定）；折叠通过行号左侧 gutter 的 ▸/▾ 箭头逐个折叠/展开，支持 Markdown 标题/代码围栏、缩进块（Python 等）、括号块（JSON 等）；落盘内容永远为全文
- **格式化排版**：Ctrl+Shift+I 对 JSON / XML / HTML / Python / Bash 排版（Python/Bash 优先调用系统 black/ruff/shfmt，缺失时提示安装）
- **简繁转换**：菜单「工具」或编辑区右键，简⇄繁转换（调用系统 opencc，缺失时提示安装）；有选区时只转换选中文字，无选区整篇
- **Markdown 预览**：源码 / 分屏 / 实时预览三种模式，支持标题、列表、引用、表格、代码高亮（Pygments）
- **状态栏消息**：保存结果、替换计数、排版结果、错误提示等瞬时消息显示在底部状态栏（主题色高亮，几秒后自动消失），不弹浮层
- **远程文件直编**：命令菜单「打开远程文件」或左上角「新建标签」左侧远程图标打开统一连接弹框——粘贴完整 `http(s)://`、`dav(s)://` 或 `sftp://user:pass@host:22/path` 链接自动识别协议并加密保存、直接打开目标（指文件即下载、指目录即直达该层）；已保存连接以斜体列出，同一主机不同路径各自独立保留不互相覆盖，支持单条清除与「全部清除」；浏览并下载远端文本文件到本地缓存、建立关联标签直编；云同步设置弹框「服务器地址」同样支持粘贴完整 `dav://` 链接自动拆分四栏；自动保存仅写本地缓存与内部库，**Ctrl+S 才写回远端**（WebDAV 带 If-Match / SFTP 以 mtime+size 比对，走打开时的原连接），远端被他人变更时弹「对比 / 覆盖远端 / 重载远端」三选一（对比复用双栏差异窗口）；删除文档连带清理绑定
- **快速跳转与跳转行号**：Ctrl+P 模糊快速跳转——数据源为笔记库全部文档 + 可选「项目目录」（弹框内设置并持久化，复用目录搜索的文件遍历策略），子序列模糊匹配（连续/词边界/前缀加权），↑/↓ 选择、Enter 打开；Ctrl+J 输入 1 基行号定位到该行
- **管道外部命令**：命令菜单 / 编辑区右键「管道外部命令…」——有选区时仅将选中文字经 stdin 交给外部命令（/bin/sh，支持 sort / awk / 管道链），stdout 回写选区，无选区则作用于整篇；命令历史与常用预设持久化；超时、非零退出码、输出超 20 MB 均报错不写回
- **文档对比**：菜单「工具」→「对比文档…」打开独立只读对比窗口——左侧从全部笔记库选一篇，右侧从磁盘选一个文本文件（可输入路径回车或点「浏览…」）；`difflib` 逐行差异高亮（删除红 / 新增绿 / 占位灰），两侧行按 opcode 对齐、行数恒等，滚动按视口比例双向联动；头部另提供「只看差异」（仅显示差异块及上下各 3 行，git 风格，开关可切回全量）与「跳转差异」（↑/↓ 按钮或 Alt+↑/↓ 快捷键在差异块间循环跳转，头部计数显示第 n/m 处，两侧同步定位）；不修改任何笔记，不参与主窗口会话恢复
- **版本历史**：手动保存（Ctrl+S 写回本机文件 / 另存为）时自动拍一份全文快照，内容未变化不重复记录，每篇保留最近 20 份，存于应用数据目录 `versions/<文档ID>/`；菜单「工具」→「版本历史…」或编辑区右键「历史版本」（行操作下方）打开快照列表（时间 + 大小，时间倒序），每条提供「对比」（当前内容 ↔ 快照双栏只读 diff，复用文档对比的行对齐与高亮，同样具备只看差异 / 跳转差异 / 滚动比例联动）与「恢复」（恢复前自动把当前内容另拍快照防误操作，恢复后可继续编辑再保存）；删除文档时连带清理其快照
- **预览块工具条**：预览页代码块、引用块右上角内嵌「换行 / 复制」「复制」按钮排（块顶留白让位，不遮挡块内内容），随明暗主题变色——「换行」为块内自动换行开关（长行折行显示而非横向滚动，按下态反色提示）；「复制」为无格式纯文本复制（代码块复制代码原文，引用块复制渲染文本且嵌套引用不重复计入）；代码块默认折行可由设置「编辑与滚动 → 代码块自动换行」全局开启并永久生效，开启后新渲染块默认折行、按钮呈按下态，块内「换行」仍可单独切换
- **分屏滚动同步**：分屏下源码 ↔ 预览双向跟随，覆盖全部支持的格式（Markdown / HTML 按标题锚点段内线性插值，滚动全程连续无跳变；纯文本按滚动比例对齐）；移动光标、打字、拖动滚动条预览均实时跟进且位置精确对应，滚动预览源码同步定位；YAML front matter 不参与锚点计数；防回声拉扯（程序性滚动上报锁 + 落地回声抑制双保险）。状态栏「同步」开关（或设置弹框 →「分屏滚动同步」）可随时关闭/开启，关闭时双向滚动同步与光标跟随一并停用，偏好持久化
- **数学公式**：KaTeX，LaTeX 语法（`$...$` 行内 / `$$...$$` 块级）
- **Mermaid 流程图**：本地离线渲染（```` ```mermaid ```` 代码块）
- **图片管理**：拖放或菜单「插入图片…」——文档已关联本机文件时写**相对路径引用**（不复制图片，便于与 Markdown 一起移动/版本管理）；尚未关联文件时复制到应用资源目录并按内容去重
- **文件关联**：`gscratchpad a.md` 或 Nautilus「用 Gscratchpad 打开」，多文件各开一标签、重复文件只切标签；应用已开着时在同一窗口打开
- **PDF 导出**：WeasyPrint 真分页（行不被切半、文字矢量可选中可搜索、A4 排版），weasyprint 缺失时自动回退位图导出并提示
- **查找替换**：Ctrl+F / Ctrl+H，支持正则、区分大小写与**转义**开关；`\n` `\t` `\r` `\\` `\xHH` `\uHHHH` 按控制字符解释（查找与替换都生效）；「全部替换」带**仅选区**开关，整批合并为一次撤销
- **撤销 / 重做**：标题栏按钮 + Ctrl+Z / Ctrl+Shift+Z（或 Ctrl+Y）；整段操作合并为一次撤销；折叠/展开不计入撤销栈
- **行操作**：命令菜单「行操作」或编辑区右键——重复此行、删除此行、上移此行、下移此行、分割此行、合并选取行、上方/下方插入空行、删除重复行、删除空行、行排序（分大小写升/降序、不分大小写升/降序、按字数升/降序、随机排序）；单行动作作用于选区覆盖的整行（无选区为光标行），去重/删空行/排序无选区时作用于全文，执行前自动展开折叠
- **目录搜索**：Ctrl+Shift+F——对真实目录递归搜索，结果按文件分组；双击打开并定位到关键词
- **目录批量替换**：Ctrl+Shift+H——先预览、按文件勾选后执行；保留原编码/BOM/换行符，执行前自动备份
- **主题切换**：标题栏月亮/太阳按钮，日间/夜间即时切换并持久化
- **文本片段**：自定义模板（`{{cursor}}` 光标落点、`{{date}} {{time}} {{title}}` 变量），可录制快捷键；触发词 Tab 展开
- **编辑进度记忆**：光标行号随手记入 meta，重新打开回到上次的位置
- **清理与维护**：清除已关闭的笔记（破坏性确认、单事务删除）；清理并压缩数据库（只处理本应用数据目录，绝不触碰关联的本机原文件）
- **侧边文件管理器**：F9 开关，原生停靠分栏（贴边、显隐时挤压正文；拖拽分隔条调宽度）；四个视图——笔记（三视图 + 四种排序 + 筛选）、文件夹（应用内归类）、磁盘（`$HOME` 真实文件树、懒加载、四种排序）、大纲（结构化标题/节点目录）；选中后自动收起可开关，Esc 关闭
- **文档大纲**：Markdown 按 CommonMark 规则识别 ATX/Setext 标题，HTML 识别 h1..h6；XML 元素嵌套树（标签名）、KML 优先 `<name>` 文本（回退容器标签名）、JSON 对象键路径（含数组下标）、Python `class`/`def`、Shell 函数、YAML/TOML/INI 键与 section；支持按层级折叠（顶部行「- 全折」「+ 全展」，条目 `-`/`+` 开关，同一标签的左栏大纲页与页内大纲栏共享折叠状态、按标签独立）；页内大纲栏在正文右侧、三模式全显、可拖拽调宽（全局统一）、开合带 180ms 位移动画，与正文及标签栏同底色无缝；源码模式精确跳行、预览模式滚动定位（代码类按行号比例）；分屏滚动同步锚点插值仍只用于 md/html
- **窗口框体**：设置弹框（Ctrl+,）→「全屏模式」（F11，进入/退出全屏，会话级）与「无边框模式」（Ctrl+Alt+B，隐藏标题栏——窗口移动交给系统 Super 拖拽 / Alt+F7，偏好持久化并启动回放）与「高亮光标行」（默认开，GtkSourceView 内置 current-line，颜色随明暗主题）
- **内存自控**：预览面板不可见超 90 秒销毁 WebView；KaTeX/Mermaid 仅当文档真的含公式/图表时才注入
- **打开/保存本机文件**：Ctrl+O 多选打开文本文件；Ctrl+S 已关联文件原子写回，未关联时另存为
- **打字机模式与设置宽度**：标题栏打字机图标单一入口——跟随滚动、行遮罩（仅光标行清晰，其余行褪色）、5 档光标行视口百分比与 4 档页面宽度百分比全部平铺在一级菜单；Ctrl+Shift+T 切跟随，Ctrl+Shift+M 循环宽度
- **命令菜单**：Ctrl+K——静态分组（文档 / 编辑 / 行操作 / 视图 / 工具）+ 动态「已关闭」「片段」+ 顶部搜索框，每条命令右侧显示真实生效的快捷键；列表底部提供无组头独立行「设置…」「关于 Inksolk」「退出」，「工具」组首项为「对比文档…」；各具体设置项以 search_only 平铺表供 Ctrl+K 搜索命中并聚焦弹框对应行；静态分组默认全部折叠，组名折叠态持久化；三条尾行无分隔线、浏览态不预选，视觉一致
- **独立设置弹框**：Ctrl+, 或命令菜单「设置…」打开横版三列 `Adw.Dialog`（显示与外观 / 编辑与滚动 / 专注写作，一屏免滚动），14 项偏好以 `Adw.SwitchRow` 开关 / `Adw.ComboRow` 下拉直观显示当前态、即时生效并持久化（全屏为会话级）；底部保留「片段与自动补全…」「云同步设置…」「键盘快捷键」三个二级入口
- **捕获接口（capture v1）**：供其它程序把笔记写入本应用（详见下文）

## 与文件管理器关联

DEB 里带 `MimeType=text/plain;text/markdown;application/xml;application/json;application/vnd.google-earth.kml+xml;text/x-python;application/x-shellscript;...`（涵盖 22 种格式的系统 MIME）与 `Exec=gscratchpad %U`，装完即可：

```bash
# 命令行直接打开（多个文件会各开一个标签；已打开则切到该标签）
gscratchpad ~/notes/todo.md
gscratchpad a.md b.txt

# 设为 .md 的默认程序
gio mime text/markdown io.github.gscratchpad.Gscratchpad.desktop
# 恢复 gedit
gio mime text/markdown org.gnome.gedit.desktop
```

- 安装**不会**自动抢默认关联，只在「打开方式」里出现（Nautilus 右键 → 打开方式）
- 应用已开着时双击文件，会在**同一个窗口**新开标签，不会起第二个进程
- `text/plain` 也在声明里，所以 `.txt`/`.log` 的「打开方式」同样能看到它
- 应用被回收/最小化时同样生效：文件路径会先挂起，窗口建好后立刻打开

**装完不生效的两个常见原因**：① 旧进程还在跑（旧代码没有文件处理），必须完全退出再启动；② Nautilus 缓存了应用列表，`nautilus -q` 或重新登录一次即可。

## 数据布局

```
~/.local/share/gscratchpad/
├── gscratchpad.db       # SQLite（WAL）：文档内容、标题、格式、顺序、状态
├── gscratchpad.db-wal   # WAL 日志（崩溃恢复）
├── notes/               # 每个文档的内容镜像文件（原子写入）
├── assets/<doc-id>/     # 未关联本机文件的文档导入图片时的资源目录
├── replace-backups/     # 目录批量替换的自动备份（按时间戳分目录）
└── recovery/            # 写前恢复日志（提交成功后自动清除）
```

## 供其它程序调用（capture v1）

外部应用（PDF/EPUB 阅读器等）可把笔记写入本应用。纯写方向，无读取/更新/删除接口。

**D-Bus（主通道，Python/GTK 应用）**：

```
目标:  io.github.gscratchpad.Gscratchpad
路径:  /io/github/gscratchpad/Gscratchpad
接口:  org.gtk.Actions，方法 Activate("capture", [<参数元组>])
参数:  GVariant (ssssss)——text, title, book, page, key, mode
```

注意：动作名是裸名 `capture`，**不带** `app.` 前缀（`app.capture` 是进程内 `activate_action()` 的写法）。`Activate` 完整签名为 `(sava{sv})`，platform_data 是必填项（传空字典 `{}`）。

- `mode` 为 `create` 或 `append`（缺省 append，action 通道必须显式传）
- `key` 全局唯一，调用方必须自带命名空间前缀（如 `lectula:<书 id>`）；同 key 的 `create` 幂等返回既有文档
- `append` 永不覆盖既有内容，追加块为行首独立一行 `---` 分隔 + 引用块（书名 · 页码 · 时间）
- **book/page 传裸内容**：book 不带 `《》`（引用行的书名号由本程序添加）；page 放「第N章 · 1/2 页」这类描述
- 调用为 fire-and-forget，无返回值；成功判据 = `Activate` 无 `GLib.Error`
- 可用性探测：`org.gtk.Actions.DescribeAll` 中含 `capture` 即可用

**命令行（降级通道，任意语言）**：

```
gscratchpad --capture-title <s> --capture-book <s> --capture-page <s> \
            --capture-key <s> --capture-mode <create|append> (- | --capture-text <s>)
```

- 正文二选一：末尾单独 `-`（stdin 读入 utf-8）或 `--capture-text <s>`
- 退出码：`0` 成功 / `1` 参数错误 / `2` 服务不可达 / `3` 校验失败 / `4` 落盘异常；stdout 保持为空
- 实例运行中 → 经 `org.gtk.Application.CommandLine` 转发并带回真实退出码；未运行 → 本地直落数据目录，不建窗不常驻
- 校验在转发前本地完成，失败时绝不触碰运行中的实例

**约束**：正文 utf-8、禁 NUL、单次 ≤ 1MB（批量导出请逐条调用）；key ≤ 256 字符且不含空白；title ≤ 200 字符。调用方不得直接读写本应用数据目录或 SQLite。

## 快捷键

| 快捷键 | 功能 |
| --- | --- |
| Ctrl+Z / Ctrl+Shift+Z | 撤销 / 重做（Ctrl+Y 同重做） |
| Ctrl+N | 新建标签 |
| Ctrl+W | 关闭当前标签（保留文档） |
| Ctrl+Tab / Ctrl+Shift+Tab | 下一个 / 上一个标签 |
| Ctrl+1…9 | 切换到指定标签 |
| Ctrl+F / Ctrl+H | 当前文档内查找 / 替换 |
| Ctrl+J | 跳转到指定行号 |
| Ctrl+P | 快速跳转（笔记库 + 项目目录模糊搜索） |
| Ctrl+Shift+F | 在目录中搜索（跨文件） |
| Ctrl+Shift+H | 目录批量替换（先预览、自动备份） |
| Ctrl+O | 打开本机文件（可多选，拖入文件同样有效） |
| Ctrl+S | 保存到本机文件（未关联时另存为；自动保存不依赖它） |
| Ctrl+Shift+P | 源码 ⇄ 预览切换 |
| Ctrl+Shift+I | 格式化排版（JSON/XML/HTML/Python/Bash） |
| F2 | 重命名标签 |
| F9 | 显示 / 隐藏侧边栏 |
| Ctrl+K | 打开命令菜单 |
| Ctrl+, | 打开独立设置弹框 |
| Ctrl+Shift+E | 片段与自动补全设置 |
| （自定义） | 片段快捷键在设置里录制 |

## 片段与触发词

- 片段 = 名称 + 模板 + 可选快捷键，存在文档库 meta 里（随库备份）。
- 模板语法：`{{cursor}}` 光标落点；`{{date}}` `{{time}}` `{{datetime}}` `{{title}}` 变量；`\n` `\t` `\r` `\\` 转义；未知写法原样保留——bash 的 `$VAR`、`printf "%s\n"` 不会被吃掉。
- 录制快捷键时按 Esc 取消；只按修饰键不算；无修饰键只接受 F1–F12。
- 与核心快捷键冲突时弹出「仍然改绑」，「恢复默认快捷键」可一键还原。
- Tab 展开只在光标前恰好是触发词且前面是词边界时生效；`life` 里的 `ife` 不会展开。

## 侧边栏

侧栏是 **Gtk.Paned 外原生式分栏**：侧栏占满窗口全高，顶栏（含 Markdown 工具栏）与底栏只在右侧内容列、随侧栏开合一起被挤压/释放；贴边、扁平、无圆角阴影，带 180ms 顺滑位移动画；分隔条可拖拽调整宽度且下次展开沿用。标题居中于内容列。Markdown 大纲是编辑器内的页内大纲栏（F8 开关、Esc 关闭，默认展开），位于每个标签页**右侧**、可拖拽调宽且全局统一，开合同样带 180ms 位移动画，源码/分屏/预览三模式全显；外侧栏浅灰底，页内大纲 / 标签栏 / 正文统一取 `@view_bg_color`，两栏均无边框线，标签栏上下边框线同步去除，仅保留标签之间的细短渐隐竖线。左上角模式按钮中「分屏预览」「实时预览」使用自定义 PNG 图标，随明暗主题自动黑/白重着色。

- **笔记**：三种视图——「最近更新」（含已关闭的文档）、「未关闭」、「按格式」分组；排序下拉（最近更新 / 最早更新 / 标题 A→Z / Z→A，中文跟随系统 locale）；搜索框按标题即时筛选；右键可重命名、移动到文件夹、永久删除。
- **文件夹**：应用内的笔记归类，不动磁盘上的任何文件。右上角＋新建；笔记行可拖到文件夹上或右键移动；删除文件夹只是把其中笔记移回「未归档」。
- **磁盘**：从主目录出发的真实文件树，只显示文件夹与文本类文件，隐藏目录、`.git`/`node_modules` 与二进制自动跳过；目录懒加载，单目录超过 400 项截断提示；排序按钮可切换名称/最近修改/按类型；单击即打开，右键可打开/显示/复制路径。
- **大纲**：Markdown / HTML 文档的标题目录（围栏代码块、缩进代码、HTML 注释里的 `#` 不会误判），以及 XML / KML / JSON / Py / Sh / YAML / TOML / INI 的结构节点目录（见「文档大纲」）。顶部行「- 全折」「+ 全展」一键收放全部层级，条目左侧 `-`/`+` 折叠/展开其子标题；同一标签的左栏大纲页与页内大纲栏共享折叠状态，不同标签互相独立。点击标题：源码模式按标题文本校验后精确跳到所点行，预览模式对 md/html 按标题文字匹配 DOM 并滚动定位、短暂高亮，对代码/数据格式按行号比例定位。

## 目录搜索与替换

数据源始终是**你自己选择的真实目录**，不会碰应用内部的笔记库：

1. **目录搜索**（Ctrl+Shift+F）：选目录后输入关键词，结果按文件分组；单击只是选中，双击才打开该文件并跳到对应行；右键有「替换此内容…」。
2. **目录批量替换**（Ctrl+Shift+H）：先「预览替换」，确认后执行；执行前二次确认并自动备份。改动查找/替换内容会作废旧预览。

行为细节：递归子目录、字面量替换（可切正则）、UTF-8/GB18030 自动识别、BOM 与 CRLF 原样保留、二进制与大文件跳过；预览之后若文件被其他程序改动，该文件会被跳过。

**转义**：非正则模式下 `\n` `\t` `\r` `\\` 被解释成实际字符；正则模式下直接用 re 语法（`\1` 反向引用由 re 处理）。

## 内存占用

1. **预览空闲回收**：预览面板不可见超过 90 秒后销毁 WebView；阈值可用 `GSCRATCHPAD_PREVIEW_IDLE=<秒>` 覆盖。
2. **KaTeX / Mermaid 按需加载**：渲染时先判断正文是否真的含公式/图表，没有就完全不注入。

## 测试

```bash
# 单元测试
/usr/bin/python3 -m unittest discover -s tests -p "test_*.py"

# GUI 自动化测试（每项独立数据目录）
SCRATCHPAD_DATA_DIR=/tmp/sp-a /usr/bin/python3 tests/gui_test.py write        # 写入三标签
SCRATCHPAD_DATA_DIR=/tmp/sp-a /usr/bin/python3 tests/gui_test.py write --kill # SIGKILL 崩溃模拟
SCRATCHPAD_DATA_DIR=/tmp/sp-a /usr/bin/python3 tests/gui_test.py verify       # 重启恢复验证
SCRATCHPAD_DATA_DIR=/tmp/sp-b /usr/bin/python3 tests/gui_test.py autosave
SCRATCHPAD_DATA_DIR=/tmp/sp-c /usr/bin/python3 tests/gui_test.py closetab
SCRATCHPAD_DATA_DIR=/tmp/sp-d /usr/bin/python3 tests/gui_test.py preview
SCRATCHPAD_DATA_DIR=/tmp/sp-e /usr/bin/python3 tests/gui_test.py image
SCRATCHPAD_DATA_DIR=/tmp/sp-f /usr/bin/python3 tests/gui_test.py pdf
SCRATCHPAD_DATA_DIR=/tmp/sp-g /usr/bin/python3 tests/gui_test.py find
SCRATCHPAD_DATA_DIR=/tmp/sp-h /usr/bin/python3 tests/gui_test.py dark
```

更多端到端脚本（侧边栏、片段、目录搜索、维护、内存等）见 `tests/` 目录。

## 架构

```
src/scratchpad/
├── application.py    # 应用入口、快捷键、样式
├── command_menu.py   # 命令菜单：分组命令 + 搜索框（Ctrl+K），支持无组头独立行与 search_only 表
├── settings_dialog.py# 独立设置弹框：横版三列 SwitchRow / ComboRow（Ctrl+,）
├── window.py         # 主窗口：标签管理、自动保存调度、菜单、状态栏
├── editor.py         # 编辑器标签页：GtkSourceView、查找替换、拖放
├── folding.py        # 源码折叠引擎（物理移除 + 影子恢复，落盘恒为全文）
├── formats.py        # 格式注册表：22 种 format 的显示名/图标/GtkSource/Pygments/扩展名映射（单一事实来源）
├── formatter.py      # JSON/XML/HTML/Python/Bash 格式化排版（纯函数）
├── fssearch.py       # 目录搜索与批量替换（编码/BOM/换行保真、备份、并发校验）
├── fssearch_ui.py    # 目录搜索 / 批量替换 对话框
├── snippets.py       # 文本片段：模板渲染、加速键规范化、触发词表（纯逻辑）
├── snippets_ui.py    # 片段与自动补全设置
├── keymap.py         # 核心快捷键表
├── sidebar.py        # 侧边栏：笔记列表、文件夹、磁盘树、大纲
├── outline.py        # 大纲解析入口与 Markdown / HTML 解析（纯逻辑）
├── structured_outline.py # XML/KML/JSON/Py/Sh/YAML/TOML/INI 结构化大纲（纯逻辑）
├── preview.py        # WebKitGTK 6.0 预览面板（空闲回收、滚动位置保持）
├── markdown_render.py# Markdown → HTML（公式/Mermaid 占位保护、按需加载、净化）
├── pdfexport.py      # 双管线：WeasyPrint 真分页 / 位图回退 → A4 PDF
├── store.py          # SQLite 持久化层（WAL、事务、journal 恢复）
├── assets.py         # 图片导入（SHA-256 去重）
└── paths.py          # XDG 路径解析
```

## 已知限制

1. **PDF 导出依赖 weasyprint**：缺失或运行失败时自动回退位图快照管线并状态栏提示；位图管线文字不可选中。
2. Mermaid 仅保证 mermaid 10.9.1 核心图形；渲染失败时预览中显示原始文本与错误说明，不影响文档内容。
3. 行内公式语法为 `$...$`，未匹配成对的 `$` 按原文显示。

## 故障排查

- **确认当前运行的是哪份代码**：`gscratchpad --version` 会打印版本与代码目录。本应用是单实例应用：升级后若旧窗口还开着，需先完全退出（Ctrl+Q）再启动。
- **快捷键完全不响应**：用 `GSCRATCHPAD_KEYDEBUG=1 gscratchpad` 启动，主窗口收到的每个按键都会打印到 stderr。若按键无输出，说明在到达应用前就被环境消耗掉（输入法/系统级快捷键），与应用内绑定无关。
