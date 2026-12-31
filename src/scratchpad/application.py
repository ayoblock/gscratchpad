"""应用入口与快捷键绑定。"""

from __future__ import annotations

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import paths  # noqa: E402
from .capture import CaptureError, capture_document, run_capture_cli  # noqa: E402
from .keymap import ACCELS  # noqa: E402
from .store import Store  # noqa: E402
from .window import ScratchpadWindow  # noqa: E402

_APP_CSS = """
.scratchpad-editor {
  font-family: "Source Code Pro", "JetBrains Mono", "DejaVu Sans Mono", monospace;
  font-size: 11pt;
}
/* 三栏无缝配色：外侧栏浅灰，页内大纲 / 标签栏 / 正文全部用 @view_bg_color
   （GtkSource.View 的 .view 与预览 HTML 的 --bg 均取此色；此前误用
   @window_bg_color 导致 #fafafb 与正文 #ffffff 出现肉眼可见色差） */
@define-color gs_sidebar_bg #f2f2f0;
@define-color gs_editor_bg @view_bg_color;

/* 标签栏上下边框线来自内部 .box 的 box-shadow / 背景，须命中 .box 才能去掉 */
tabbar.scratchpad-tabbar {
  padding: 0 4px;
  border-top: none;
  border-bottom: none;
  box-shadow: none;
  background: @gs_editor_bg;
}
tabbar.scratchpad-tabbar .box {
  background-color: @gs_editor_bg;
  color: @window_fg_color;
  border: none;
  box-shadow: none;
}
tabbar.scratchpad-tabbar tab,
tabbar.scratchpad-tabbar tab:hover,
tabbar.scratchpad-tabbar tab:active,
tabbar.scratchpad-tabbar tab:checked {
  background: transparent;
  box-shadow: none;
  border: none;
}
/* 标签页之间的竖划线：保留，改为细短竖线、上下两端渐隐（覆盖主题通高分隔线） */
tabbar.scratchpad-tabbar tabbox > separator {
  min-width: 1px;
  margin-top: 10px;
  margin-bottom: 10px;
  background-color: transparent;
  background-image: linear-gradient(
    to bottom,
    transparent 0%,
    alpha(@window_fg_color, 0.24) 50%,
    transparent 100%
  );
}
headerbar {
  box-shadow: none;
}
tabbox > .tab-close-button { margin: 0; }
window {
  background: @gs_editor_bg;
}

/* 标题栏「Aa」开关：尺寸与其它标题栏图标按钮统一（34×34）、不加粗。
   字重必须显式 normal——libadwaita 主题给所有 button 默认 bold（实测
   strings 提取规则：`…, button { min-height: 24px; … font-weight: bold; }`） */
button.md-toggle {
  min-width: 30px;
  min-height: 34px;
  padding: 0;
  font-weight: normal;
}

/* 标题栏模式按钮组、打字机入口与「Aa」开关：彻底去掉主题默认的灰底
   与阴影。Yaru 按钮的灰底来自 background-color（此前只清了渐变/边框/
   box-shadow 仍剩灰底），须一并置 transparent；Gtk.MenuButton 的可视
   按钮是其内部 button 子节点，必须用 menubutton.md-header-btn > button
   才能命中（写在 menubutton 节点上对内部按钮无效）。 */
button.md-header-btn,
menubutton.md-header-btn > button,
button.md-header-btn:hover,
button.md-header-btn:checked,
button.md-header-btn:active,
menubutton.md-header-btn > button:hover,
menubutton.md-header-btn > button:checked,
menubutton.md-header-btn > button:active {
  box-shadow: none;
  background-image: none;
  background-color: transparent;
  border-style: none;
  outline: none;
}
/* 悬停/选中保留轻微 tint（扁平按钮惯例），模式指示不丢失 */
button.md-header-btn:hover,
menubutton.md-header-btn > button:hover {
  background-color: alpha(currentColor, 0.06);
}
button.md-header-btn:checked,
menubutton.md-header-btn > button:checked {
  background-color: alpha(currentColor, 0.12);
}

/* 第二行 Markdown 工具栏（标题栏「Aa」开关控制常驻显示）：
   底色用 @window_bg_color 随编辑器明暗主题变化，下缘细分隔线；
   全部纯图标按钮，统一 28×28、无文字内边距，组间细竖线分隔 */
.md-row {
  background-color: @gs_editor_bg;
  color: @window_fg_color;
  border-bottom: none;
  padding: 4px 6px;
}
.md-row button {
  min-width: 28px;
  min-height: 28px;
  padding: 0;
  margin: 0;
  font-weight: normal;
  border-radius: 6px;
}
.md-row button:hover {
  background-color: alpha(@window_fg_color, 0.08);
}
.md-row .md-row-sep {
  background-color: alpha(@window_fg_color, 0.16);
  min-width: 1px;
  margin: 4px 5px;
}
.md-row-scroll scrollbar {
  opacity: 0;
}

/* 页内大纲栏（方案 B）：与正文同底色、无边框阴影，真正无缝，可拖拽调宽 */
.outline-inline {
  background: @gs_editor_bg;
  border: none;
  box-shadow: none;
}
.outline-inline-content {
  padding: 0 2px;
}
/* 原生停靠侧栏：浅灰底、无边框阴影，随正文挤压 */
.sidebar-dock {
  background: @gs_sidebar_bg;
  border: none;
  box-shadow: none;
}
/* 两个可拖拽 Paned 的分隔柄完全透明（保留 6px 拖拽热区），覆盖主题背景线与宽柄 */
paned.dock-paned.horizontal > separator,
paned.outline-paned.horizontal > separator,
paned.dock-paned.horizontal > separator:selected,
paned.outline-paned.horizontal > separator:selected,
paned.dock-paned.horizontal > separator.wide,
paned.outline-paned.horizontal > separator.wide {
  background-image: none;
  background-color: transparent;
  border: none;
  box-shadow: none;
  min-width: 6px;
  margin: 0;
  padding: 0;
}
paned.dock-paned.horizontal > separator:dir(ltr),
paned.outline-paned.horizontal > separator:dir(ltr) {
  margin: 0;
  padding: 0;
}
/* 深色主题下外栏保持浅灰的相对层次；页内大纲始终与正文同色 */
window.dark .sidebar-dock { background: #2c2c2a; }
@media (prefers-color-scheme: dark) {
  .sidebar-dock { background: #2c2c2a; }
}
/* 旧悬浮卡片样式保留兼容，不再用于大纲 */
.sidebar-float {
  background: @sidebar_bg_color;
  border: 1px solid alpha(@window_fg_color, 0.12);
  border-radius: 16px;
  box-shadow: 0 6px 20px alpha(black, 0.20), 0 1px 3px alpha(black, 0.14);
}
.gscratchpad-sidebar {
  padding: 4px 2px 2px 2px;
}
.outline-inline list.navigation-sidebar,
.sidebar-float list.navigation-sidebar,
.sidebar-dock list.navigation-sidebar {
  background: transparent;
}
/* 大纲顶部「- 全折」「+ 全展」与条目折叠开关：扁平小按钮，去主题默认粗体/阴影 */
.outline-act,
.outline-toggle {
  min-width: 0;
  min-height: 22px;
  padding: 1px 5px;
  margin: 0;
  font-weight: normal;
  border-radius: 5px;
  box-shadow: none;
  background-image: none;
  background-color: transparent;
  border-style: none;
  outline: none;
}
.outline-act label,
.outline-toggle label {
  font-weight: normal;
  font-size: 11px;
}
.outline-toggle {
  min-width: 18px;
  min-height: 18px;
  padding: 0;
}
.outline-act .outline-act-icon,
.outline-toggle label {
  font-weight: bold;
}
.outline-act:hover,
.outline-toggle:hover {
  background-color: alpha(@window_fg_color, 0.08);
}
.outline-act:active,
.outline-toggle:active {
  background-color: alpha(@window_fg_color, 0.14);
}
/* 批注栏输入区：无边框下划线输入框 + 无边框纸飞机发送按钮（1.18.53） */
entry.annotation-entry {
  background: transparent;
  background-color: transparent;
  background-image: none;
  border: none;
  border-bottom: 1px solid alpha(@window_fg_color, 0.30);
  border-radius: 0;
  box-shadow: none;
  outline: none;
  padding: 4px 2px;
  min-height: 24px;
}
entry.annotation-entry:focus {
  border-bottom-color: @accent_color;
  box-shadow: none;
  outline: none;
}
button.annotation-send {
  min-width: 26px;
  min-height: 26px;
  padding: 2px;
  margin: 0;
  border: none;
  border-radius: 5px;
  background: transparent;
  background-image: none;
  box-shadow: none;
  outline: none;
  color: @accent_color;
}
button.annotation-send:hover {
  background-color: alpha(@window_fg_color, 0.08);
}
button.annotation-send:active {
  background-color: alpha(@window_fg_color, 0.14);
}

/* 磁盘树：普通 Box 里的行（不用 ListBox，见 sidebar.py 里的说明） */
.disk-tree {
  padding: 2px 4px;
}
.disk-row {
  min-height: 26px;
  padding: 0 2px;
  border-radius: 8px;
}
.disk-row:hover {
  background: alpha(@window_fg_color, 0.07);
}
.disk-row-current {
  background: alpha(@accent_bg_color, 0.24);
}
/* 目录搜索结果：同样是普通 Box 行（双击打开、右键菜单） */
.hit-results {
  padding: 2px 4px 8px 4px;
}
.hit-row {
  min-height: 26px;
  padding: 1px 6px;
  border-radius: 8px;
}
.hit-row:hover {
  background: alpha(@window_fg_color, 0.07);
}
.hit-row-current {
  background: alpha(@accent_bg_color, 0.24);
}
.hit-file-head {
  min-height: 28px;
}

/* 1.18.30 状态栏压缩：主题给所有 button 默认 min-height 24px + 上下
   padding，是状态栏高度的主项；收到 20px 高、无纵向 padding，条状
   容器上下边距也从 4px 收到 2px。Yaru 的 .toolbar 类自带约 6px 纵向
   padding（实测条状高度 38 = 按钮 22 + 类 padding 12 + 边距 4），
   必须显式覆盖为 0，否则按钮压了条形不变。 */
.scratchpad-statusbar {
  padding-top: 0;
  padding-bottom: 0;
}
.scratchpad-statusbar button,
.scratchpad-statusbar menubutton > button {
  min-height: 20px;
  padding-top: 0;
  padding-bottom: 0;
  margin-top: 1px;
  margin-bottom: 1px;
}
.scratchpad-statusbar label {
  font-size: 12px;
}
/* 1.18.36：Ctrl+K 命中设置项后短暂高亮对应行 */
.settings-focus-highlight {
  background: alpha(@accent_color, 0.22);
}
/* 1.18.42：状态栏瞬时消息（替代弹框式 toast） */
label.status-flash {
  color: @accent_color;
}

/* 1.18.38 压缩标题栏左右图标间距：Yaru 给 headerbar 按钮默认 min-width 34px，
   收至 30px、去左右 padding，配合 window.py 把 start/end Box spacing 收到 0。
   窗口控件（最小化/最大化/关闭）保持 34px 不变，避免系统标题栏按钮变形。 */
headerbar.gs-header button,
headerbar.gs-header menubutton > button {
  min-width: 30px;
  padding-left: 0;
  padding-right: 0;
}
headerbar.gs-header windowcontrols button {
  min-width: 34px;
}

/* 1.18.38 缩小大纲行距：Yaru 的 .navigation-sidebar > row 默认
   min-height:36px + margin-bottom:2px，配合 OutlineRow 上下 4px margin 偏高；
   大纲列表统一收到 26px 行高、行间 0，条目 Box 上下边距在代码里收至 1px。 */
list.navigation-sidebar.outline-list > row {
  min-height: 26px;
  margin: 0 8px 0;
}
"""

ACCELS = ACCELS  # 兼容旧引用；真正的表在 keymap.py（避免与 window.py 循环导入）


class ScratchpadApp(Adw.Application):
    def __init__(self) -> None:
        # HANDLES_OPEN：让文件管理器（Nautilus 双击 / 右键打开方式）与我们自己的
        # 命令行都能把文件交给应用。没有这个 flag，GApplication 会直接丢弃文件参数
        # （只打一行 "This application can not open files."，桌面启动时看不见）。
        # HANDLES_COMMAND_LINE：外部 CLI 捕获（capture v1）经 org.freedesktop.
        # Application.CommandLine 转发到主实例、带真实退出码（见 capture.py）。
        # 两者叠加时文件参数由 do_command_line 自行分派（get_files → open）。
        super().__init__(
            application_id=paths.APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_OPEN
            | Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.store: Store | None = None
        self.window: ScratchpadWindow | None = None

        for name in (
            "capture-title",
            "capture-book",
            "capture-page",
            "capture-key",
            "capture-mode",
            "capture-text",
        ):
            self.add_main_option(
                name, 0, GLib.OptionFlags.NONE, GLib.OptionArg.STRING, "", ""
            )

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_string(_APP_CSS)
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
        for action, accels in ACCELS.items():
            self.set_accels_for_action(action, accels)

    def _ensure_store(self) -> Store:
        """建库（幂等）。捕获通道不开窗也要落库，所以与 _ensure_window 解耦。"""
        if self.store is None:
            self.store = Store()
            recovery_notes = self.store.open()
            for note in recovery_notes:
                print(note, file=sys.stderr)
        return self.store

    def _ensure_window(self) -> ScratchpadWindow:
        """建好主窗口（幂等）。首次启动带文件时 do_open 先于 do_activate，
        那时窗口还不存在——所以建窗口的逻辑必须能被两边复用。"""
        if self.window is not None:
            return self.window

        self._ensure_store()

        self.window = ScratchpadWindow(self, self.store)
        self.window.restore_session()
        return self.window

    def do_activate(self) -> None:
        window = self._ensure_window()
        window.ensure_placeholder_tab()
        window.present()

    def do_open(self, files, n_files: int, _hint: str) -> None:
        """处理命令行 / 文件管理器传来的文件（HANDLES_OPEN）。

        - 首次启动：GApplication 只 emit "open"、不会 emit "activate"，
          所以这里要自己把窗口建出来
        - 已运行时：主实例收到本信号，开成新标签并前置窗口
        - %U 传进来的是 URI 形式，GFile 会自动解析成本地路径
        """
        local_paths: list[str] = []
        remote_uris: list[str] = []
        for gfile in files or []:
            path = gfile.get_path()
            if path:
                local_paths.append(path)
            elif gfile.get_uri():
                remote_uris.append(gfile.get_uri())

        window = self._ensure_window()
        window.present()
        if local_paths:
            window.open_file_paths(local_paths)
        for uri in remote_uris:
            # 只支持本地文件：open_file_paths 走的是 Path 语义
            print(f"gscratchpad: 跳过非本地文件 {uri}", file=sys.stderr)
            window.show_status(f"只能打开本机文件：{uri}", 5)
        # 文件全都打不开（路径无效 / 非本地）时，别留下一个空窗口
        window.ensure_placeholder_tab()

    def do_shutdown(self) -> None:
        if self.store is not None:
            try:
                self.store.flush()
                self.store.close()
            except Exception:  # noqa: BLE001
                pass
        Adw.Application.do_shutdown(self)

    # ---------------------------------------------------------- 捕获接口（capture v1）

    def do_command_line(self, command_line) -> int:  # noqa: ANN001
        """命令行入口。

        - 带 --capture-* / "-"：转发通道的捕获（run_capture_cli 自身不再转发）
        - 否则维持既有行为：文件参数走 open（do_open），无参则激活窗口

        注意：本机 PyGObject 未绑定 GApplicationCommandLine.get_files，
        文件参数从 get_arguments 自行计算（跳过选项与 "-"）。
        """
        args = list(command_line.get_arguments())
        if any(a == "-" or a.startswith("--capture-") for a in args[1:]):
            code = run_capture_cli(
                args[1:],
                allow_forward=False,
                stderr=sys.stderr,
                store_factory=self._ensure_store,
                close_store=False,
            )
            command_line.set_exit_status(code)
            return code

        files = [
            Gio.File.new_for_commandline_arg(a)
            for a in args[1:]
            if not a.startswith("-")
        ]
        if files:
            # HANDLES_COMMAND_LINE 下文件分派归本方法，仍走 do_open 语义
            self.do_open(files, len(files), "")
        else:
            self.activate()
        return 0

    def _on_capture_action(self, _action, parameter) -> None:  # noqa: ANN001
        """app.capture action：(ssssss) text,title,book,page,key,mode。"""
        try:
            text, title, book, page, key, mode = parameter.unpack()
        except (GLib.Error, TypeError, ValueError) as exc:
            print(f"gscratchpad: capture 参数无效：{exc}", file=sys.stderr)
            return
        try:
            self._ensure_store()
            doc_id, doc_title, created = capture_document(
                self.store,
                text=text,
                title=title,
                book=book,
                page=page,
                key=key,
                mode=mode,
            )
        except CaptureError as exc:
            # action 无返回值通道：失败只能 toast（窗口存在时）+ stderr
            if self.window is not None:
                self.window.show_status(f"捕获失败：{exc}", 6)
            print(f"gscratchpad: capture 失败（exit {exc.code}）：{exc}", file=sys.stderr)
            return
        if self.window is not None:
            self.window.on_captured(doc_id, doc_title, created)

    def _register_app_actions(self) -> None:
        about = Gio.SimpleAction.new("about", None)
        about.connect("activate", lambda *_: self._show_about())
        self.add_action(about)

        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self.quit())
        self.add_action(quit_action)

        capture_action = Gio.SimpleAction.new(
            "capture", GLib.VariantType.new("(ssssss)")
        )
        capture_action.connect("activate", self._on_capture_action)
        self.add_action(capture_action)

    def _show_about(self) -> None:
        dialog = Adw.AboutDialog(
            application_name=paths.APP_NAME,
            application_icon=paths.APP_ID,
            developer_name="Inksolk contributors",
            version=paths.APP_VERSION,
            website="https://example.invalid/gscratchpad",
            issue_url="https://example.invalid/gscratchpad/issues",
            copyright="© 2026 Inksolk contributors",
            license_type=Gtk.License.MIT_X11,
        )
        dialog.add_acknowledgement_section("技术栈", ["GTK4", "libadwaita", "GtkSourceView 5", "WebKitGTK 6.0", "SQLite"])
        # 便于确认「当前运行的到底是哪份代码」——排查快捷键等问题时很有用
        dialog.add_acknowledgement_section("运行位置", [str(Path(__file__).resolve().parent)])
        dialog.present(self.window)


def main() -> int:
    if "--version" in sys.argv or "-v" in sys.argv:
        print(f"gscratchpad {paths.APP_VERSION}（{Path(__file__).resolve().parent}）")
        return 0
    # CLI 捕获在进入 GApplication 之前拦截：未运行时本地直落（不建窗不常驻），
    # 已运行时经 org.freedesktop.Application.CommandLine 转发并带回真实退出码。
    if any(a == "-" or a.startswith("--capture-") for a in sys.argv[1:]):
        return run_capture_cli(sys.argv[1:])
    app = ScratchpadApp()
    app._register_app_actions()
    return app.run(sys.argv or ["gscratchpad"])


if __name__ == "__main__":
    sys.exit(main())
