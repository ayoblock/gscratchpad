# Android 版功能与实现说明

> 工程：`android/`（Gradle，单 `:app` 模块，namespace `io.github.gscratchpad`）。
> 概览与安装见根目录 [README](../README.md)，工程化与发布见 [ANDROID_ENGINEERING.md](ANDROID_ENGINEERING.md)。

## 1. 功能总表

| 领域 | 功能 |
|---|---|
| 持久化 | 输入停止 300ms 自动保存；SQLite WAL + 单写线程 + 写前恢复日志 + 内容镜像，镜像级中断恢复，强杀进程后最后一批输入零丢失；重启恢复标签、内容与光标/阅读位置 |
| 编辑内核 | CodeMirror 6 单资产内联，WebView（CodeMirror 6 in WebView）承载；语法高亮、行号、源码折叠（markdown / brace / indent 策略）、中文输入法合成、查找替换（正则 / 大小写 / 仅选区 / 整批一步撤销）、撤销重做 |
| 编辑交互 | Markdown 格式编辑栏（撤销/重做、H1–H3、加粗/斜体/删除线/高亮/行内代码、引用/无序/有序/待办、链接、代码块）；选区上下文浮栏（复制/剪切/粘贴/全选）；长按选词与自绘选择手柄；代码/数据格式按行号比例定位 |
| 文档管理 | 主页最近/全部/文件夹三态列表；按打开时间排序；新建、重命名、删除、清除已关闭笔记（只删应用内记录，不动本机原文件）、清理孤儿文件与压缩数据库；弹出式文档列表切换（列当前文档同目录全部文档） |
| 预览 | 编辑器 ↔ 预览同页互斥切换；markdown-it + KaTeX 公式 + Mermaid 流程图按需注入，净化非法协议与 frontmatter/HTML 注释；预览块工具条——代码块右上角「换行 / 复制」（换行 = 块内自动换行开关，复制 = 无格式纯文本）、引用块右上角「复制」（渲染纯文本，嵌套引用不重复计入）；大纲浮层；PDF 打印导出（A4，可深色导出） |
| 分屏与滚动同步 | 平板双栏（`smallestScreenWidthDp ≥ 600` 自动开启）；分屏滚动同步事件化双向联动，标题锚点 + 无标题文档比例对齐兜底；底部编辑栏、状态栏显示 `Ln L, Col C · N 行 · M 字` |
| 文件访问 | File 直读工作目录与打开文件（应用内逐级浏览真实目录，上级不越界）；绑定工作目录后新建/另存默认落入该目录；原子写回（fsync + 读回校验 + 原子换名）；SAF 另存中性 MIME 不改写后缀；云盘等位置 SAF 次入口；按扩展名白名单放行文档类后缀，二进制拒绝 |
| 云与同步 | WebDAV 云备份与恢复（每设备独立 zip，恢复时从云端列表点选）；多端同步（打开应用时自动同步、手动立即同步；`(updated_at, device_id)` 新者胜、删除墓碑传播、双变冲突败者生成独立冲突文档）；口令加密存储 |
| 外观与偏好 | 日间 / 夜间 / AMOLED 主题、字体三段（无衬线 / 等宽 / 衬线）、编辑字号与阅读字号、行高、自动折行、全屏阅读；设置页与页内设置共用偏好；应用深色卡片风格的弹出菜单与对话框 |
| 其它 | capture v1（CAPTURE Intent / ACTION_SEND）、桌面备份包导入、文本片段、物理键盘快捷键、命令面板、图标栏与溢出菜单分组、导出备份 |

## 2. 包结构与模块

```
android/app/src/main/java/io/github/gscratchpad/
├── MainActivity.kt              单 Activity：标签、编辑、预览、打开/另存、PDF、导入、CAPTURE/SEND
├── GscratchpadApp.kt            持有 AppContainer
├── AppContainer.kt              手写 DI + bootstrap + saveAndFlush（进程级）
├── data/  Schema / SqlDb / AndroidSqlDb / DbHelper / DocumentDao /
│          MirrorStore / RecoveryManager / AssetStore / SaveQueue / DocumentRepository / DraftJournal
├── domain/model/                 Document / Format / Folder / DocState / SaveState
├── domain/fold/FoldModel.kt      折叠区间（markdown / brace / indent）
├── domain/search/TextSearch.kt   查找替换（纯逻辑）
├── platform/                     TextCodec / SafFileGateway / FileGateway / FileDirectPolicy /
│                                 FileDirPolicy / FileOpenPicker / WorkDirPolicy / StorageAccess /
│                                 PreviewHost(+PreviewHtml) / PdfExporter / CloudBackup /
│                                 SyncDav / SyncEngine / SaveAsPolicy / OpenPolicy / FolderPolicy /
│                                 MarkdownFeatures / MarkdownSanitizer / ScrollSync / HeadingIndex
├── capture/                      CaptureContract / CaptureValidator / CaptureService
├── importlib/                    DesktopImporter.kt
└── feature/editor/EditorController.kt
```

## 3. 关键实现要点

| 模块 | 要点 |
|---|---|
| `Schema` | v5 DDL 与桌面字段兼容；`statements()` 按 `;` 拆分逐条执行 |
| `SqlDb` | 驱动无关接口：Android 用 `SQLiteDatabase`，JVM 测试用 sqlite-jdbc |
| `DbHelper` | WAL + `synchronous=FULL` + `busy_timeout=10000`；PRAGMA 走 `rawQuery` |
| `SaveQueue` | 300ms 防抖合并、单线程串行、journal→DB→删 journal→镜像；DB 失败退避重试；旧快照丢弃 |
| `RecoveryManager` | 启动回放：journal revision > 库内才回填并重写镜像 |
| `DraftJournal` | 输入即刻合并写 `files/recovery/<docId>.json`，独立守护线程，关文档即清 |
| `MirrorStore` | `notes/<id>.<ext>` 原子写（`.tmp`→`fsync`→rename），清另一扩展名 |
| `AssetStore` | SHA-256 前 12 位去重，`assets/<docId>/<sha>.<ext>` |
| `TextCodec` | BOM 识别、严格 UTF-8 失败回退 GB18030、CRLF→LF 归一、写回按原 style 还原 |
| `SafFileGateway` | 同目录临时文件 + 读回校验 + 替换；不可行时 truncate 覆盖，返回 `ATOMIC_RENAME` / `IN_PLACE` |
| `FileGateway` / `FileDirectPolicy` | 已授权且可映射为合法共享路径时 File 原子写（fsync + `Files.move(ATOMIC_MOVE)`），失败回退 SAF |
| `FileDirPicker` / `FileOpenPicker` | `MANAGE_EXTERNAL_STORAGE` 下逐级列举真实目录与文档文件，起点可设为绑定工作目录，上级不越界 |
| `PreviewHost` | `appassets.androidplatform.net` 域名隔离；`/static/` 走 assets，`/assets/` 走私有图片；JS 桥仅收 `ready` / `onScroll` / `copyText` 等动作 |
| `DesktopImporter` | manifest.schema 校验；事务导入；冲突 revision 大者胜，相同比 `updated_at`，败者写 `conflicts/<id>.md`；过滤 `window_*`、`source_path:*`、`SKIP_ON_IMPORT` |
| `CloudBackup` | WebDAV PUT / HEAD / GET + Basic auth；每设备独立 zip 名 `gscratchpad-cloud-<device-id>.zip`；PROPFIND 列目录供点选恢复 |
| `SyncEngine` / `SyncDav` | 每设备目录 manifest.json + docs.zip + assets 内容寻址；三态合并规划器；MKCOL/PROPFIND 走原生 HTTP socket；冲突败者生成独立冲突文档，删除传播败者保全到 `recovery/sync-<ts>/` |

## 4. 预览管线与查找替换

预览走「JS 内渲染」：原生只向 WebView 推 Markdown 源文，不做整页 HTML 拼接。

| 层 | 实现 |
|---|---|
| 资源托管 | `WebViewAssetLoader`：`/static/` → assets 根；`/assets/` → `files/assets`（文档内图片） |
| 壳层 | `PreviewHtml.buildShell(dark, needsMath, needsMermaid, ...)`：CSS + 按需注入 KaTeX / Mermaid + markdown-it，输出空壳 |
| 渲染 | `window.gsRender(src)`：`md.render` → 标题补 `id=hN` → `renderMath()` → `renderMermaid()` → 注入预览块按钮 → 通知原生 `ready` |
| 推送 | 原生 `evaluateJavascript("window.gsRender(" + JSONObject.quote(md) + ")")`，须 `webView.post { }` |
| 滚动与大纲 | `ScrollSync` + `HeadingIndex`（ATX / Setext 标题，跳过围栏），事件化双向推送；`gsOpenOutline()` 标题浮层 |

`domain/search/TextSearch.kt`：`SearchOptions(regex, caseSensitive)`、`ReplaceOutcome(text, count)`、`findAll`、`replaceAll`（正则分组 `$1`、`\$` 转义、零宽匹配跳过）。界面为页内查找条：查询框、替换框、`.*` 正则开关、`Aa` 大小写开关、命中计数、「全部替换」。

## 5. 编辑器宿主

编辑器是 Activity 内常驻 WebView，挂成 `TYPE_APPLICATION_PANEL` 子窗口；界面归一为「Compose 文档列表 + WebView 编辑器」两屏。

- 面板与页内 UI：`#palette` / `#outline` / `#settings` / `#docs` / `#moremenu` / `#selbar` / `#toolbar` 等覆盖层做在 WebView 页内（`position:absolute` + z-index），动作表由 Kotlin 单源下发（`EditorActions.all` → `NativeEditor.setMoreMenu`），分组渲染、事件委托。
- 导航与返回：初始挂载设 `alpha=0` + `FLAG_NOT_TOUCHABLE` + `FLAG_NOT_FOCUSABLE`；头像栏/面包屑 `#bar` / `#crumb`；子窗口 BACK 转发到 `OnBackPressedDispatcher`，主页态返回键一次退出。
- 偏好回传：页内改字号/行高/折行 → `AndroidEditor.onPrefsChanged(json)` → `SharedPreferences("editor-prefs")`，下次 `onReady` 回灌；光标/阅读位置按 docId 归档，重开以光标行居中恢复。
- 自动化入口（调试用）：`am start -n io.github.gscratchpad/.MainActivity --es openDoc <id> --es openPanel <palette|outline|settings> --es runAction <share|saveAs|foldAll|...> --es split true`；自检动作 `selfCheckFind / selfCheckEdit / selfCheckGolden / cloudSelfCheck / safSelfCheck`。

## 6. 测试与门禁

JVM 单测 / 契约测试 / Compose UI 冒烟 / 覆盖率门禁 / Lint / 包体预算；覆盖率生成 `gradle :app:jacocoDebugUnitTest`，报告在 `app/build/reports/jacoco/jacocoDebugUnitTest/`。具体门禁任务与复现命令见 [ANDROID_ENGINEERING.md](ANDROID_ENGINEERING.md) §7、§10。

## 7. 已知限制

- Python / Bash 格式化排版（black / ruff / shfmt）、简繁转换（OpenCC JNI）、目录批量替换、WeasyPrint 真分页不在 Android 端实现范围；PDF 走系统打印对话框输出。
- 部分 ROM 的 SAF provider 不支持 `deleteDocument`，`.old` 冗余备份可能残留；已在授权时优先 File 直读写回以规避。
- 鸿蒙 2.0（Android 10 基座）上 legacy 外部存储写权限未兑现，外存写回报 EACCES 时应用内保存与恢复不受影响，并有明确提示。
- 平板双栏在窄屏手工开启时面包屑空间受限；无标题文档分屏比例对齐依赖 CodeMirror 虚拟滚动高度估算，为近似值。
