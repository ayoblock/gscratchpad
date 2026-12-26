"""独立设置弹框（1.18.36）：横版多列，持久设置项以开关 / 下拉直接呈现状态。

设计要点：
- 数据驱动：由主窗口提供列定义与 get/set 回调，弹框不直接触碰 Store 或
  GtkSource 细节，状态一律从既有偏好来源读取，合并为单一事实来源。
- 横版免滚动：Adw.Dialog + Adw.ToolbarView + Adw.HeaderBar，三列
  Adw.PreferencesGroup + 底部一行二级入口，一屏内完整呈现。
- 常量控件：bool 用 Adw.SwitchRow，枚举用 Adw.ComboRow，二者天然显示
  当前态，跨重启保留；会话级项（全屏）在副标题注明不记忆。
- 搜索定位：focus_setting(key) 供 Ctrl+K 命中具体设置项后聚焦并短暂高亮。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402


@dataclass(frozen=True)
class ToggleSetting:
    key: str
    title: str
    subtitle: str
    get: Callable[[], bool]
    set: Callable[[bool], None]


@dataclass(frozen=True)
class ChoiceSetting:
    key: str
    title: str
    subtitle: str
    options: tuple[tuple[str, str], ...]  # (内部值, 展示文案)
    get: Callable[[], str]
    set: Callable[[str], None]


Setting = ToggleSetting | ChoiceSetting


@dataclass(frozen=True)
class SettingsColumn:
    title: str
    items: tuple[Setting, ...]


@dataclass(frozen=True)
class SettingsLink:
    title: str
    on_activate: Callable[[], None]


class SettingsDialog(Adw.Dialog):
    """横版、免滚动的独立设置弹框。"""

    def __init__(
        self,
        columns: tuple[SettingsColumn, ...],
        links: tuple[SettingsLink, ...],
    ) -> None:
        super().__init__()
        self.set_title("设置")
        self.set_content_width(920)
        self._syncing = False
        self._rows: dict[str, Gtk.Widget] = {}
        self._items: dict[str, Setting] = {}
        self._highlight_id: int | None = None

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="设置", subtitle="偏好即时生效并自动保存"))
        # 1.18.38：不手动 pack_end 关闭按钮——libadwaita 1.9 的 Adw.Dialog
        # 自带 AdwSheetControls 圆形关闭按钮（右上角 X），再手动加一个会出现
        # 两个 X 并排。只保留弹框自带的那一个。
        toolbar.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.set_margin_top(14)
        body.set_margin_bottom(12)
        body.set_margin_start(18)
        body.set_margin_end(18)

        columns_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=18, hexpand=True
        )
        for column in columns:
            col_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
            col_box.append(
                Gtk.Label(label=column.title, xalign=0, css_classes=["heading"])
            )
            group = Adw.PreferencesGroup()
            for item in column.items:
                row = self._build_row(item)
                row.set_name(item.key)
                self._rows[item.key] = row
                self._items[item.key] = item
                group.add(row)
            col_box.append(group)
            columns_box.append(col_box)
        body.append(columns_box)

        if links:
            links_box = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True
            )
            for link in links:
                btn = Gtk.Button(label=link.title)
                btn.connect("clicked", lambda *_b, cb=link.on_activate: cb())
                links_box.append(btn)
            body.append(links_box)

        toolbar.set_content(body)
        self.set_child(toolbar)

    def _build_row(self, item: Setting) -> Gtk.Widget:
        if isinstance(item, ToggleSetting):
            row = Adw.SwitchRow(title=item.title, subtitle=item.subtitle)
            row.set_active(bool(item.get()))
            row.connect("notify::active", lambda r, *_ps, it=item: self._on_toggle(it, r))
            return row
        labels = [label for _, label in item.options]
        values = [value for value, _ in item.options]
        model = Gtk.StringList.new(labels)
        row = Adw.ComboRow(title=item.title, subtitle=item.subtitle, model=model)
        current = item.get()
        row.set_selected(values.index(current) if current in values else 0)
        row.connect("notify::selected", lambda r, *_ps, it=item: self._on_choice(it, r))
        return row

    def _on_toggle(self, item: ToggleSetting, row: Adw.SwitchRow) -> None:
        if self._syncing:
            return
        value = bool(row.get_active())
        item.set(value)
        self._syncing = True
        try:
            row.set_active(bool(item.get()))
        finally:
            self._syncing = False

    def _on_choice(self, item: ChoiceSetting, row: Adw.ComboRow) -> None:
        if self._syncing:
            return
        idx = row.get_selected()
        if 0 <= idx < len(item.options):
            item.set(item.options[idx][0])
        self._syncing = True
        try:
            current = item.get()
            values = [value for value, _ in item.options]
            row.set_selected(values.index(current) if current in values else 0)
        finally:
            self._syncing = False

    def refresh(self) -> None:
        """从偏好来源重新同步所有行（弹框打开时调用）。"""
        self._syncing = True
        try:
            for item in self._items.values():
                row = self._rows[item.key]
                if isinstance(item, ToggleSetting):
                    row.set_active(bool(item.get()))
                else:
                    values = [value for value, _ in item.options]
                    current = item.get()
                    row.set_selected(values.index(current) if current in values else 0)
        finally:
            self._syncing = False

    def focus_setting(self, key: str) -> bool:
        """聚焦并短暂高亮指定设置项（Ctrl+K 搜索命中后定位）。"""
        row = self._rows.get(key)
        if row is None:
            return False
        row.grab_focus()
        row.add_css_class("settings-focus-highlight")
        if self._highlight_id is not None:
            GLib.source_remove(self._highlight_id)
        self._highlight_id = GLib.timeout_add(
            1200,
            lambda: (row.remove_css_class("settings-focus-highlight"), False)[1],
        )
        return True
