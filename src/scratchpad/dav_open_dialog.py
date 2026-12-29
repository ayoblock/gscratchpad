"""远程文件浏览 / 打开弹框（1.18.44，WebDAV + SFTP 共用）。

接受统一网关（WebDavGateway / SftpGateway），列出目录与文件，选中文件后交给
宿主窗口下载到缓存并建立关联文档。网络请求在后台线程执行，结果经
GLib.idle_add 回主线程刷新，不阻塞 UI。
不手动加关闭按钮：Adw.Dialog 自带 CSD（避免双 X）。
"""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk, Pango  # noqa: E402


class DavOpenDialog(Adw.Dialog):
    def __init__(self, gateway, *, on_open, title: str = "打开远程文件",
                 subtitle: str = "", initial_dir: str = "") -> None:
        super().__init__()
        self._gateway = gateway
        self._on_open = on_open
        self._dir = (initial_dir or "").strip("/")
        self._entries: list = []
        self._selected = None

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self._title = Adw.WindowTitle(title=title, subtitle=subtitle)
        header.set_title_widget(self._title)
        toolbar.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                       margin_start=12, margin_end=12, margin_top=10, margin_bottom=10)
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.path_entry = Gtk.Entry(placeholder_text="远端目录路径（相对配置根目录）",
                                    hexpand=True, activates_default=True)
        self.path_entry.connect("activate", self._on_path_activate)
        bar.append(self.path_entry)
        up = Gtk.Button(label="上级", css_classes=["flat"])
        up.connect("clicked", lambda *_: self._go_up())
        bar.append(up)
        refresh = Gtk.Button(label="刷新", css_classes=["flat"])
        refresh.connect("clicked", lambda *_: self.reload())
        bar.append(refresh)
        body.append(bar)

        self.listbox = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.connect("row-selected", self._on_row_selected)
        self.listbox.connect("row-activated", self._on_row_activated)
        scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True, min_content_height=260)
        scroller.set_child(self.listbox)
        body.append(scroller)

        self.status = Gtk.Label(label="", css_classes=["dim-label", "caption"], xalign=0)
        body.append(self.status)

        self.open_btn = Gtk.Button(label="打开", css_classes=["suggested-action"],
                                   halign=Gtk.Align.END, sensitive=False)
        self.open_btn.connect("clicked", self._on_open_clicked)
        body.append(self.open_btn)

        toolbar.set_content(body)
        self.set_child(toolbar)
        self.set_content_width(640)
        self.set_content_height(460)
        self.reload()

    def _join(self, name: str) -> str:
        return f"{self._dir.strip('/')}/{name}".strip("/") if self._dir.strip("/") else name

    def reload(self) -> None:
        directory = self._dir
        self.path_entry.set_text(directory)
        self.status.set_label("正在读取目录…")
        self.open_btn.set_sensitive(False)
        self._selected = None

        def worker():
            try:
                return self._gateway.list(directory, include_dirs=True), None
            except Exception as exc:  # noqa: BLE001
                return [], str(exc)

        def on_ready(res):
            entries, err = res
            self._entries = (
                sorted(entries, key=lambda e: (not e.is_dir, (e.name or "").lower()))
                if err is None else []
            )
            self.status.set_label(
                err or (f"{len(self._entries)} 项" if self._entries else "（空目录）")
            )
            self._render()
            return False

        def run():
            res = worker()
            GLib.idle_add(lambda: on_ready(res))

        threading.Thread(target=run, daemon=True).start()

    def _render(self) -> None:
        child = self.listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.listbox.remove(child)
            child = nxt
        for entry in self._entries:
            row = self._build_row(entry)
            row.gs_entry = entry  # type: ignore[attr-defined]
            self.listbox.append(row)

    @staticmethod
    def _build_row(entry) -> Gtk.ListBoxRow:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8,
                      margin_start=8, margin_end=8, margin_top=3, margin_bottom=3)
        icon = Gtk.Label(label="目录" if entry.is_dir else "文件",
                         css_classes=["dim-label", "caption"])
        icon.set_size_request(28, -1)
        box.append(icon)
        name = Gtk.Label(label=(entry.name or "") + ("/" if entry.is_dir else ""),
                         xalign=0, hexpand=True,
                         ellipsize=Pango.EllipsizeMode.END)
        box.append(name)
        if entry.size is not None and not entry.is_dir:
            box.append(Gtk.Label(label=f"{entry.size} B",
                                 css_classes=["dim-label", "caption"]))
        row = Gtk.ListBoxRow()
        row.set_child(box)
        return row

    def _on_row_selected(self, _listbox, row) -> None:
        entry = getattr(row, "gs_entry", None) if row is not None else None
        self._selected = entry if (entry is not None and not entry.is_dir) else None
        self.open_btn.set_sensitive(self._selected is not None)

    def _on_row_activated(self, _listbox, row) -> None:
        entry = getattr(row, "gs_entry", None)
        if entry is None:
            return
        if entry.is_dir:
            self._dir = self._join(entry.name or "")
            self.reload()
        else:
            self._selected = entry
            self._on_open_clicked()

    def _go_up(self) -> None:
        parts = [p for p in self._dir.strip("/").split("/") if p]
        self._dir = "/".join(parts[:-1])
        self.reload()

    def _on_path_activate(self, *_args) -> None:
        self._dir = self.path_entry.get_text().strip().strip("/")
        self.reload()

    def _on_open_clicked(self, *_args) -> None:
        entry = self._selected
        if entry is None or entry.is_dir:
            return
        remote = self._join(entry.name or "")
        self._on_open(remote, entry)
        self.close()


class RemoteConnectDialog(Adw.Dialog):
    """统一「打开远程文件」连接弹框（1.18.45）：粘贴 dav:// / sftp:// 链接或复用已保存连接。

    - 粘贴完整链接自动识别协议（dav/davs/http(s) → WebDAV，sftp → SFTP）；
    - 若已有已保存连接，提供一键快捷入口；
    - 不手动加关闭按钮：Adw.Dialog 自带 CSD（避免双 X）。
    """

    def __init__(self, *, on_url, on_saved,
                 webdav_desc: str = "", sftp_desc: str = "") -> None:
        super().__init__()
        self._on_url = on_url
        self._on_saved = on_saved

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(
            Adw.WindowTitle(title="打开远程文件", subtitle="WebDAV / SFTP")
        )
        toolbar.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                       margin_start=16, margin_end=16, margin_top=14, margin_bottom=14)
        body.append(Gtk.Label(
            label="粘贴完整 http(s)://、dav(s):// 或 sftp:// 链接直接打开，也可选用已保存的连接。",
            xalign=0, wrap=True,
        ))
        self.entry = Gtk.Entry(
            placeholder_text="http(s)://… / dav(s)://… / sftp://user:pass@host:22/path",
            activates_default=True, hexpand=True,
        )
        self.entry.connect("activate", self._on_connect)
        body.append(self.entry)

        if webdav_desc or sftp_desc:
            saved = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            saved.append(Gtk.Label(label="已保存的连接：", xalign=0,
                                   css_classes=["dim-label", "caption"]))
            for scheme, desc in (("webdav", webdav_desc), ("sftp", sftp_desc)):
                if not desc:
                    continue
                btn = Gtk.Button(css_classes=["flat"])
                lbl = Gtk.Label(label=f"{scheme.upper()}：{desc}", xalign=0)
                attrs = Pango.AttrList()
                attrs.insert(Pango.attr_style_new(Pango.Style.ITALIC))
                attrs.insert(Pango.attr_weight_new(Pango.Weight.NORMAL))
                lbl.set_attributes(attrs)
                btn.set_child(lbl)
                btn.connect("clicked", lambda *_s, s=scheme: self._use_saved(s))
                saved.append(btn)
            body.append(saved)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8,
                         halign=Gtk.Align.END)
        cancel = Gtk.Button(label="取消")
        cancel.connect("clicked", lambda *_: self.close())
        connect = Gtk.Button(label="连接", css_classes=["suggested-action"])
        connect.connect("clicked", self._on_connect)
        footer.append(cancel)
        footer.append(connect)
        body.append(footer)

        toolbar.set_content(body)
        self.set_child(toolbar)
        self.set_content_width(560)
        self.set_content_height(300)
        self.entry.grab_focus()

    def _on_connect(self, *_args) -> None:
        if self._on_url(self.entry.get_text()):
            self.close()

    def _use_saved(self, scheme: str) -> None:
        self._on_saved(scheme)
        self.close()
