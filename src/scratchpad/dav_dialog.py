# -*- coding: utf-8 -*-
"""云同步配置对话框（对齐 zibsolk ui/sync_dialog.py 的字段与操作）。

借鉴「在目录中搜索」的展现：Adw.Dialog + Adw.ToolbarView + Adw.HeaderBar，
左侧「WebDAV 服务器」、右侧「同步域与操作」两栏紧凑排布，一屏内完成全部操作，
无需滚动。
"""
from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")

from gi.repository import Adw, Gio, GLib, Gtk, Pango  # noqa: E402

from .dav_client import WebDavConfig  # noqa: E402
from .dav_config import POLICY_LABELS, POLICIES  # noqa: E402


def _field(title: str, widget: Gtk.Widget) -> Gtk.Box:
    """紧凑字段：上标签、下输入控件，横向撑满所在列。"""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
    box.append(Gtk.Label(label=title, xalign=0, css_classes=["dim-label", "caption"]))
    widget.set_hexpand(True)
    box.append(widget)
    return box


def _section(title: str) -> Gtk.Label:
    return Gtk.Label(label=title, xalign=0, css_classes=["heading"])


class SyncDialog(Adw.Dialog):
    def __init__(self, config: WebDavConfig | None, sync_dir: Path | None,
                 policy: str, on_apply, on_sync, parent=None):
        super().__init__()
        self._on_apply, self._on_sync = on_apply, on_sync
        self._parent = parent
        self.set_title("云同步设置（WebDAV）")
        self.set_content_width(760)
        # 不再固定内容高度：由内容自然撑起，底部不留空白"下巴"
        self._sync_dir = Path(sync_dir) if sync_dir else None
        self._picked_dir: Path | None = None

        cfg = config or WebDavConfig("")
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(
            Adw.WindowTitle(title="云同步设置（WebDAV）")
        )
        toolbar.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.set_margin_top(12)
        body.set_margin_bottom(8)
        body.set_margin_start(16)
        body.set_margin_end(16)

        # ---- 左右两栏：左侧 WebDAV 服务器设置，右侧其它项
        columns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20, hexpand=True)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                       hexpand=True, homogeneous=False)
        left.append(_section("WebDAV 服务器"))
        self.url = Gtk.Entry(
            text=cfg.server_url, placeholder_text="https://dav.example.com/dav"
        )
        self.root = Gtk.Entry(text=cfg.root, placeholder_text="可空，如 notes")
        self.user = Gtk.Entry(text=cfg.username)
        self.passw = Gtk.PasswordEntry()
        if cfg.password:
            self.passw.set_text(cfg.password)
        left.append(_field("服务器地址", self.url))
        left.append(_field("远端根路径（可空）", self.root))
        left.append(_field("用户名", self.user))
        left.append(_field("密码", self.passw))
        # 支持粘贴完整链接（如 dav://user:pass@host/dav/root）自动拆分四栏
        self._url_filling = False
        self.url.connect("changed", self._on_url_changed)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                        hexpand=True, homogeneous=False)
        right.append(_section("同步域与操作"))

        # 本地同步目录（递归含子目录）
        right.append(
            Gtk.Label(
                label="本地同步目录", xalign=0,
                css_classes=["dim-label", "caption"],
            )
        )
        self.dir_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.dir_lbl = Gtk.Label(
            label=str(self._sync_dir) if self._sync_dir else "（未选择）",
            xalign=0, ellipsize=Pango.EllipsizeMode.END, hexpand=True,
        )
        # 文件夹图标按钮置于「未选择」前方（扁平无阴影，仅 tooltip 说明用途）
        dir_btn = Gtk.Button(
            icon_name="folder-open-symbolic", tooltip_text="选择同步目录",
            valign=Gtk.Align.CENTER, css_classes=["flat"],
        )
        dir_btn.set_size_request(34, 34)
        dir_btn.connect("clicked", lambda *_: self._pick_dir())
        self.dir_btn = dir_btn
        self.dir_row.append(dir_btn)
        self.dir_row.append(self.dir_lbl)
        right.append(self.dir_row)

        # 冲突策略：三个选项竖向铺展（互斥单选）
        right.append(
            Gtk.Label(label="冲突策略", xalign=0, css_classes=["dim-label", "caption"])
        )
        self.policy = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True
        )
        self.policy_radios: list[Gtk.CheckButton] = []
        self._policy_lock = False
        active_idx = POLICIES.index(policy) if policy in POLICIES else 0
        for idx, label in enumerate(POLICY_LABELS):
            rb = Gtk.CheckButton(
                label=label, active=(idx == active_idx), valign=Gtk.Align.CENTER
            )
            rb.connect("toggled", self._on_policy_toggled, idx)
            self.policy_radios.append(rb)
            self.policy.append(rb)
        right.append(self.policy)

        # 上次同步结果（状态独占一行，按钮统一收到底部操作栏）
        self.report_lbl = Gtk.Label(
            label="上次同步结果：尚未执行", xalign=0, hexpand=True,
            ellipsize=Pango.EllipsizeMode.END, css_classes=["dim-label"],
        )
        right.append(self.report_lbl)

        columns.append(left)
        columns.append(right)
        body.append(columns)

        # ---- 底部一行：全部动作按钮统一宽度、居中、等距排列（下巴收窄：
        # homogeneous 等分取最宽按钮自然宽，不再压 104px 最小宽度）
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6,
                      halign=Gtk.Align.CENTER, homogeneous=True)
        for label, resp, style in (
            ("立即同步", "sync", []),
            ("关闭", "close", []),
            ("保存配置", "apply", []),
            ("保存并同步", "apply_sync", ["suggested-action"]),
        ):
            bar.append(self._button(label, lambda _r=resp: self._on_response(_r), style))
        body.append(bar)

        toolbar.set_content(body)
        self.set_child(toolbar)

    @staticmethod
    def _button(label: str, handler, css: list[str] | None = None) -> Gtk.Button:
        btn = Gtk.Button(label=label, valign=Gtk.Align.CENTER,
                         css_classes=css or [])
        btn.set_hexpand(True)  # homogeneous 等分统一宽度（收窄下巴）
        btn.connect("clicked", lambda *_: handler())
        return btn

    def _set_report(self, text: str) -> None:
        self.report_lbl.set_text(f"上次同步结果：{text}")

    def _pick_dir(self) -> None:
        dialog = Gtk.FileDialog(
            title="选择同步目录",
            initial_folder=Gio.File.new_for_path(str(self._sync_dir))
            if self._sync_dir and self._sync_dir.is_dir() else None,
        )
        dialog.select_folder(self._parent, None, self._on_dir_chosen, None)

    def _on_dir_chosen(self, dialog, result, _data) -> None:
        try:
            file = dialog.select_folder_finish(result)
        except GLib.Error:
            return
        if file is None or not file.get_path():
            return
        self._sync_dir = Path(file.get_path())
        self.dir_lbl.set_label(str(self._sync_dir))

    def _on_url_changed(self, *_args) -> None:
        if self._url_filling:
            return
        from .dav_direct import parse_dav_url

        parsed = parse_dav_url(self.url.get_text())
        if parsed is None:
            return
        self._url_filling = True
        try:
            self.url.set_text(parsed.server_url)
            self.root.set_text(parsed.root)
            self.user.set_text(parsed.username)
            self.passw.set_text(parsed.password)
        finally:
            self._url_filling = False

    def _current_config(self) -> WebDavConfig:
        return WebDavConfig(
            self.url.get_text().strip(),
            self.root.get_text().strip(),
            self.user.get_text().strip(),
            self.passw.get_text(),
        )

    def _on_policy_toggled(self, btn: Gtk.CheckButton, idx: int) -> None:
        """GTK4 无 RadioButton：手动维持三选一互斥（不取消当前选中项）。"""
        if self._policy_lock or not btn.get_active():
            return
        self._policy_lock = True
        for i, other in enumerate(self.policy_radios):
            if i != idx:
                other.set_active(False)
        self._policy_lock = False

    def _policy_name(self) -> str:
        for idx, rb in enumerate(self.policy_radios):
            if rb.get_active():
                return POLICIES[idx]
        return POLICIES[0]

    def _on_response(self, resp: str) -> None:
        if resp == "close":
            self.close()
            return
        self._on_apply(self._current_config(), self._sync_dir, self._policy_name())
        if resp == "apply":
            self._set_report("配置已保存")
            self.close()
        elif resp == "sync":
            report = self._on_sync()
            self._set_report(report.summary() if report else "同步完成")
        elif resp == "apply_sync":
            report = self._on_sync()
            self._set_report(report.summary() if report else "同步完成")
