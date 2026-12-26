# -*- coding: utf-8 -*-
"""WebDAV 云同步 GUI 冒烟测试（离线，无网络依赖，对齐 zibsolk 方案）。

覆盖：
- win.cloud-sync-settings / win.cloud-sync-now 存在，旧 sync v1 动作全缺席
- 命令菜单「工具」仅保留 2 条同步命令
- 未配置服务器时点击右上角「同步」按钮弹出云同步设置；已配置时走异步同步
- 设置对话框一屏紧凑展现（Adw.Dialog + ToolbarView，无滚动条），各字段就位
- 保存配置走 AES-256-GCM 加密写入 meta `webdav`，三态基线表可用
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
gi.require_version("WebKit", "6.0")

from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.dav_client import WebDavConfig  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-davgui-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")


def _walk(widget):
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from _walk(child)
        child = child.get_next_sibling()


class DavGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["dav-gui-test"])

    def finish(self) -> None:
        self.w().close()
        print(json.dumps(self.out, ensure_ascii=False), flush=True)

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    def s0_setup(self) -> None:
        w = self.w()
        self.out["new_actions_exist"] = all(
            w.lookup_action(name) is not None
            for name in ("cloud-sync-settings", "cloud-sync-now")
        )
        self.out["old_actions_removed"] = all(
            w.lookup_action(name) is None
            for name in ("cloud-backup-now", "cloud-import-backup", "cloud-restore")
        )
        secs = w._menu_sections()
        settings_items = [c for s in secs if s.search_only for c in s.items]
        tool = [s for s in secs if s.title == "工具"][0]
        self.out["tool_cloud_labels"] = [
            c.label for c in settings_items + tool.items
            if "云" in c.label or "同步" in c.label
        ]
        self.out["sync_button_exists"] = w.sync_button is not None
        # 未配置服务器时点击右上角同步按钮 → 弹出云同步设置
        self.out["unconfigured_before"] = not w.cloud.config_url()
        w.sync_button.emit("clicked")
        self.at(0.3, self.s1_dialog)

    def s1_dialog(self) -> None:
        w = self.w()
        dialog = getattr(w, "_cloud_dialog", None)
        self.out["unconfigured_opens_settings"] = dialog is not None
        self.out["dialog_opened"] = dialog is not None
        self.out["dialog_fully_built"] = bool(getattr(w, "_cloud_dialog_built", False))
        self.out["old_import_methods_removed"] = not hasattr(w, "show_cloud_import") \
            and not hasattr(w, "show_cloud_restore")
        self.out["manager_is_zibsolk"] = type(w.cloud).__name__ == "SyncManager"
        if dialog is not None:
            self.out["dialog_is_adw_dialog"] = isinstance(dialog, Adw.Dialog)
            self.out["dialog_layout"] = any(
                isinstance(x, Adw.ToolbarView) for x in _walk(dialog)
            )
            # Adw.Dialog 内部自带一个 ListView 滚动容器，需断言「无实际可滚动内容」
            self.out["dialog_no_scroll"] = not any(
                isinstance(x, Gtk.ScrolledWindow)
                and x.get_vadjustment().get_upper() > 0
                for x in _walk(dialog)
            )
            # 左侧服务器设置、右侧其它项（以实际渲染 x 坐标核对）
            def x_of(widget):
                ok, rect = widget.compute_bounds(dialog)
                return rect.origin.x if ok else -1

            left_xs = [x_of(getattr(dialog, n)) for n in ("url", "root", "user", "passw")]
            right_xs = [x_of(dialog.dir_row), x_of(dialog.policy), x_of(dialog.report_lbl)]
            self.out["dialog_left_right"] = (
                len(set(left_xs)) == 1 and len(set(right_xs)) == 1
                and left_xs[0] >= 0 and right_xs[0] > left_xs[0] + 100
            )
            self.out["dialog_columns_x"] = [left_xs[0], right_xs[0]]
            self.out["dialog_content_height"] = dialog.get_content_height()
            # 底部 4 个按钮：统一宽度、同一行等距、整体居中
            def bounds_of(widget):
                ok, rect = widget.compute_bounds(dialog)
                return (rect.origin.x, rect.origin.y, rect.size.width) if ok else None

            btns = [x for x in _walk(dialog)
                    if isinstance(x, Gtk.Button) and x.get_label()]
            by_label = {b.get_label(): bounds_of(b) for b in btns}
            bottom = [by_label.get(t) for t in ("立即同步", "关闭", "保存配置", "保存并同步")]
            widths = [b[2] for b in bottom]
            gaps = [round(bottom[i + 1][0] - (bottom[i][0] + bottom[i][2]), 1)
                    for i in range(3)]
            self.out["dialog_buttons_uniform_width"] = (
                len(widths) == 4 and max(widths) - min(widths) <= 1
            )
            self.out["dialog_buttons_same_row"] = (
                all(b is not None for b in bottom)
                and max(b[1] for b in bottom) - min(b[1] for b in bottom) <= 1
            )
            self.out["dialog_buttons_even_gaps"] = len(set(gaps)) == 1
            center = (bottom[0][0] + bottom[-1][0] + bottom[-1][2]) / 2
            body = dialog.get_child().get_content()
            body_b = bounds_of(body)
            self.out["dialog_buttons_centered"] = (
                body_b is not None
                and abs(center - (body_b[0] + body_b[2] / 2)) <= 2
            )
            # 目录选择：仅文件夹图标、位于「未选择」前方
            pick_b = bounds_of(dialog.dir_btn)
            lbl_b = bounds_of(dialog.dir_lbl)
            self.out["dir_pick_icon_only"] = (
                dialog.dir_btn.get_label() is None
                and dialog.dir_btn.get_icon_name() == "folder-open-symbolic"
            )
            self.out["dir_pick_before_label"] = (
                pick_b is not None and lbl_b is not None and pick_b[0] < lbl_b[0]
            )
            # 冲突策略：三个选项竖向铺展、互斥单选
            radios = dialog.policy_radios
            rbs = [bounds_of(r) for r in radios]
            self.out["policy_three_vertical"] = (
                len(radios) == 3
                and all(b is not None for b in rbs)
                and len({round(b[0], 1) for b in rbs}) == 1
                and rbs[0][1] < rbs[1][1] < rbs[2][1]
            )
            radios[1].set_active(True)
            self.out["policy_radio_selectable"] = dialog._policy_name() == "REMOTE_WINS"
            radios[0].set_active(True)
            self.out["dialog_fields"] = (
                hasattr(dialog, "url") and hasattr(dialog, "root")
                and hasattr(dialog, "user") and hasattr(dialog, "passw")
                and hasattr(dialog, "dir_row") and hasattr(dialog, "policy")
            )
            dialog.url.set_text("https://dav.example.com/dav")
            dialog.root.set_text("notes")
            dialog.user.set_text("alice")
            dialog.passw.set_text("secret123")
            dialog._on_response("apply")
        self.at(0.3, self.s2_check_config)

    def s2_check_config(self) -> None:
        w = self.w()
        raw = w.store.get_meta("webdav", "")
        self.out["config_saved"] = (
            "https://dav.example.com/dav" in raw and alice_in(raw)
            and "secret123" not in raw and "AES-256-GCM" in raw
        )
        self.out["config_reloaded"] = (
            w.cloud.config == WebDavConfig("https://dav.example.com/dav", "notes",
                                           "alice", "secret123")
        )
        # 已配置时点击右上角同步按钮 → 走异步同步，不弹设置
        self.out["sync_async_called"] = False
        w._cloud_dialog = None
        original = w.cloud.sync_async
        w.cloud.sync_async = lambda: self.out.__setitem__("sync_async_called", True)
        w.sync_button.emit("clicked")
        w.cloud.sync_async = original
        self.out["configured_no_settings"] = w._cloud_dialog is None
        w.store.put_sync_state("probe.md", {"base_etag": "e1", "last_action": "PUSH"})
        self.out["sync_state_table"] = w.store.get_sync_state("probe.md")["base_etag"] == "e1"
        w.store.remove_sync_state("probe.md")
        self.out["sync_state_removed"] = w.store.get_sync_state("probe.md") is None
        self.at(0.2, self.finish)


def alice_in(raw: str) -> bool:
    return "alice" in (raw or "")


if __name__ == "__main__":
    DavGuiTest().run()
