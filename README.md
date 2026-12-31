# Inksolk

一款**本地优先**的即时记事本：桌面版基于 GTK4 / libadwaita（Python），Android 版为 Kotlin + Compose + CodeMirror 6 原生移植。打开即写，无需手动保存；重启后标签页、正文与光标位置完整恢复；所有数据只保存在你自己的设备上，离线可用。

| 桌面版 | Android 版 |
| --- | --- |
| GTK4 + libadwaita + GtkSourceView 5 + WebKitGTK 6.0（Python） | Kotlin + Compose + WebView（CodeMirror 6，esbuild 单文件内联） |
| DEB 安装，Ubuntu 26.04 LTS | Android 8.0+（APK，arm64-v8a / x86_64） |
| 见 [docs/DESKTOP_GUIDE.md](docs/DESKTOP_GUIDE.md) | 见 [docs/ANDROID_IMPLEMENTATION.md](docs/ANDROID_IMPLEMENTATION.md) |

## 界面预览

**桌面版**

![Markdown 大纲与标题跳转](docs/screenshots/02-outline.png)
![磁盘文件树](docs/screenshots/03-disk.png)
![专注编辑（侧边栏隐藏）](docs/screenshots/04-sidebar-hidden.png)
![目录递归搜索与批量替换](docs/screenshots/07-search-results.png)

**Android 版**

![主页与最近文档](docs/screenshots/android-preview.png)

## 功能亮点

**编辑与持久化**

- 零操作持久化：输入停止 300ms 自动保存，SQLite WAL + 恢复日志保证崩溃/断电安全
- 多标签页 + 编辑进度记忆：重启后完整恢复标签、内容与光标位置
- 22 种格式（TXT / Markdown / HTML / XML / KML / JSON / PY / SH / CSS / JS / TS / YAML / TOML / C / CPP / RS / GO / JAVA / SQL / INI / CSV / TEX）语法高亮、源码折叠，按扩展名自动判定格式；代码类预览走 Pygments 整篇高亮（落盘恒为全文）
- 查找替换（正则 / 转义 / 仅选区 / 整批一步撤销）、行操作（重复/删除/移动/分割/合并/排序）、格式化排版、简繁转换
- 代码注释 / 取消注释（按语言自动采用行注释或块注释，Ctrl+/）、自用行批注 / 审阅备注（并入右侧大纲栏「大纲 / 批注」双页签，内嵌输入行添加，Ctrl+F8 切换；锚点随正文编辑漂移重定位，批注作为元数据不写入正文）

**Markdown 生态**

- 实时预览：KaTeX 公式、Mermaid 流程图本地离线渲染、代码高亮
- PDF 导出：WeasyPrint 真分页，文字矢量可选中可搜索
- 侧边栏四视图：笔记（排序/筛选）、文件夹、磁盘文件树、结构化大纲（Markdown/HTML/XML/KML/JSON/Py/Sh/YAML/TOML/INI）
- 图片相对路径引用，便于与 Markdown 一起移动/版本管理

**效率**

- 目录级搜索与批量替换：递归、编码/BOM/换行保真、执行前自动备份
- 文本片段与触发词展开（`{{cursor}}`、`{{date}}` 等变量，可录制快捷键）
- 命令菜单（Ctrl+K）：全命令搜索执行，显示真实生效的快捷键
- 版本历史：手动保存时自动拍快照（每篇保留 20 份、内容去重），时间倒序列表，双栏 diff 对比与一键恢复（恢复前自动再拍快照）
- 独立设置弹框（Ctrl+,）：横版三列，偏好即时生效并持久化（含代码块自动换行、默认打开模式：源码 / 分屏 / 预览，全局生效）
- 外挂独立十六进制编辑器：命令菜单「HEX编辑器」拉起独立窗口 `/usr/bin/gscratchpad-hex` 直接查看 / 修改二进制字节，默认只读、写回前确认并自动备份 `.hexbak`，不触碰主应用文档数据
- 文档对比 / 版本对比：独立只读窗口，逐行差异高亮、只看差异（保留上下 3 行上下文）、跳转差异、按比例滚动联动
- 远程文件直编：统一「打开远程文件」入口（命令菜单 / 左上角图标），粘贴 `http(s)://` / `dav(s)://` / `sftp://` 完整链接直达远端文件，本地缓存编辑、Ctrl+S 才写回；已保存连接支持单条与全部清除、同主机不同路径独立保留；远端已变更时可选对比 / 覆盖 / 重载，口令加密存储
- 快速跳转：Ctrl+P 模糊搜索笔记库与可选项目目录文件，跳转到行（Ctrl+J）
- 管道外部命令：把选区或无选区时的整篇文本交给 /bin/sh 命令（sort / awk / sed 等）处理并回写，超时与非零退出保护
- 行操作：增加行号、删除行首尾空格等（选区或全文），一键折叠/展开全部段落与代码块；预览页同样支持逐块与一键折叠/展开（与源码折叠态独立）
- 编码与换行：UTF-8 / UTF-8 BOM / UTF-16 / GBK 互换与 LF / CRLF 转换（平铺同列），按文档保存、写盘生效；状态栏选区字符/词统计
- capture v1 接口：D-Bus / CLI 供其它程序把笔记写入本应用（见[手册](docs/DESKTOP_GUIDE.md#供其它程序调用capture-v1)）
- WebDAV 云同步：本地选定目录 ↔ WebDAV root 逐文件无限递归双向同步，ETag 三态基线 + SHA-256 判等，冲突策略 KEEP_BOTH / REMOTE_WINS / LOCAL_WINS，`.conflict-` 副本，口令 AES-256-GCM 加密存储（见[同步协议](docs/SYNC_PROTOCOL.md)）

**Android 版特性**

- 与桌面版同构的数据模型；镜像级中断恢复，强杀进程后最后一批输入零丢失
- **File 直读工作目录与打开文件**：绑定后「打开文件」浏览器直接落在该目录，「上级」不越界；绕开部分 ROM 的 SAF 视图过滤导致的「看不到文件 / 目录缺失」
- **原子写回**：fsync + 读回校验 + 原子换名，异常中断不留半截文件；SAF 另存用中性 MIME，不会被系统改写后缀
- 编辑器 ↔ 预览同页切换、弹出式文档列表（列出同目录全部文档）、代码块换行开关与一键复制、引用块纯文本复制、Markdown 格式编辑栏、选区操作浮栏、长按选词手柄
- 维护功能与桌面对齐：清除已关闭笔记、清理孤儿文件，提示如实标注「只删应用内记录」
- 存储权限按系统版本分流：Android 11+ 用 MANAGE_EXTERNAL_STORAGE，低版本动态申请 + Android 10 兼容标志；返回键一次退出，不被常驻 WebView 面板拦截
- WebDAV 云备份与恢复（每设备独立 zip，恢复时从云端列表点选）、多端同步（打开应用时自动同步或手动立即同步）、PDF 打印导出、物理键盘快捷键、夜间模式、平板双栏、分屏滚动同步、光标/阅读位置记忆
- 偏好、大纲、命令面板、设置页、文件浏览器与长按菜单随明暗主题统一

## 安装

### 桌面版（DEB）

**一键安装**（自动解析最新 Release、补齐 APT 依赖并安装）：

```bash
curl -fL https://raw.githubusercontent.com/ayoblock/gscratchpad/main/install.sh | bash
```

指定版本可用环境变量传直链：`GSCRATCHPAD_DEB_URL=<DEB 直链>` + 上述命令。

**手动安装**：

```bash
sudo apt update
sudo apt install -y python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 \
    gir1.2-gtksource-5 gir1.2-webkit-6.0 gir1.2-javascriptcoregtk-6.0 \
    python3-pygments fonts-noto-cjk
sudo apt install ./gscratchpad_<版本>-1_all.deb   # 从 Releases 下载
```

从源码构建 DEB：`./packaging/build_deb.sh`（输出到 `dist/`）。卸载：`sudo ./scripts/uninstall.sh`。

### Android 版（APK）

从 Releases 下载对应 ABI 的 `scratchpad-<abi>-release-<版本>.apk`，或自行构建后安装：

```bash
adb install -r android/dist/scratchpad-arm64-v8a-release-<版本>.apk    # 真机（64 位）
adb install -r android/dist/scratchpad-x86_64-release-<版本>.apk      # 模拟器
```

## 构建

### 桌面版（从源码运行）

```bash
./scripts/run-dev.py
# 可选：SCRATCHPAD_DATA_DIR=/tmp/sp-test ./scripts/run-dev.py
```

依赖以 `packaging/build_deb.sh` 中的 `Depends` 为准；`vendor/gir/local/` 内含从 Ubuntu archive 提取的 typelib，未装对应 GIR 包的机器也可直接运行源码。

```bash
# 单元测试
/usr/bin/python3 -m unittest discover -s tests -p "test_*.py"
```

### Android 版

环境要求：JDK 21、Android SDK（API 36）、Gradle 9.9.1（wrapper）、Node.js（编辑器内核 esbuild 构建）。编辑器内核改动后先重建资产：

```bash
cd android/tools/editor && npm install && node build.mjs && cd ../..
```

```bash
export ANDROID_HOME=<Android SDK 路径>

gradle :app:assembleDebug            # debug 包，仅本地回归
gradle :app:testDebugUnitTest        # JVM 单测
gradle :app:coverageGate             # domain 层行覆盖 ≥80% 门禁
gradle :app:lintRelease              # lint 0 error 门禁
gradle :app:stageRelease             # 一站式发版：R8 + 规范命名 + 包体预算，汇入 android/dist/ 并清旧包
gradle :app:connectedDebugAndroidTest  # 仪器测试（需模拟器或真机）
```

> 本地签名：在 `android/keystore.properties` 配置 upload key（该文件与 `*.jks` 不入库）；缺失时回退 debug 签名。

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/DESKTOP_GUIDE.md](docs/DESKTOP_GUIDE.md) | 桌面版完整手册：功能、快捷键、capture 接口、架构、故障排查 |
| [docs/SYNC_PROTOCOL.md](docs/SYNC_PROTOCOL.md) | 桌面端 WebDAV 同步协议 |
| [docs/ANDROID_IMPLEMENTATION.md](docs/ANDROID_IMPLEMENTATION.md) | Android 功能与实现说明 |
| [docs/ANDROID_ENGINEERING.md](docs/ANDROID_ENGINEERING.md) | Android 工程化与发布（工具链、门禁、签名、打包、复现命令） |
| [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md) | 发布检查单 |
| [docs/archive/](docs/archive/) | 历史与决策文档归档（不进主文档树） |

## License

[MIT](LICENSE)
