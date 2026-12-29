"""统一「打开远程文件」入口端到端 GUI 测试（1.18.45）。

用法：/usr/bin/python3 tests/test_remote_open_gui.py
输出 JSON（ensure_ascii=False），全部断言键为 true 即通过。

覆盖：
1. 命令菜单「文档」只保留单一「打开远程文件」，「编辑」快速跳转不含 Goto Anything；
2. 左上角「新建标签」左侧存在远程入口图标，点击激活 win.remote-open；
3. 无 WebDAV 配置时点击入口弹出统一连接弹框（修复「无反应」）；
4. 粘贴完整 http:// 链接直接指向文件 → 立即下载并建立关联文档；
5. 粘贴完整 http:// 链接指向目录 → 浏览弹框直接定位到该层；
6. 粘贴完整 sftp:// 链接 → 保存 SFTP 配置并直达远端目标。
"""

from __future__ import annotations

import json
import os
import stat as stat_mod
import sys
import tempfile
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "vendor"))
sys.path.insert(0, str(PROJECT / "tests"))
os.environ["GI_TYPELIB_PATH"] = os.pathsep.join(
    [str(PROJECT / "vendor" / "gir" / "local"), "/usr/lib/x86_64-linux-gnu/girepository-1.0"]
)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
gi.require_version("WebKit", "6.0")

from gi.repository import Gio, GLib, Gtk  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.sftp_direct import SftpGateway  # noqa: E402
from test_dav_direct import DavStub  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-remoteopen-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")

STUB = DavStub()
URL = STUB.start()
STUB.files["/dav/root/a.md"] = b"# link file\n"
STUB.etags["/dav/root/a.md"] = "v1"


class _FakeAttr:
    def __init__(self, is_dir=False, size=0, mtime=100.0):
        self.st_mode = (stat_mod.S_IFDIR | 0o755) if is_dir else (stat_mod.S_IFREG | 0o644)
        self.st_size = size
        self.st_mtime = mtime


class _FakeSftp:
    def stat(self, path):
        if path.endswith("/Downloads"):
            return _FakeAttr(is_dir=True)
        raise FileNotFoundError(path)

    def listdir_attr(self, path):
        return [_FakeAttr(is_dir=True)]


def _find(widget, typ, pred=lambda _w: True):
    if isinstance(widget, typ) and pred(widget):
        return widget
    child = widget.get_first_child()
    while child is not None:
        got = _find(child, typ, pred)
        if got is not None:
            return got
        child = child.get_next_sibling()
    return None


def _text(page) -> str:
    b = page.buffer
    return b.get_text(b.get_start_iter(), b.get_end_iter(), False)


class RemoteOpenGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict = {}
        self._orig_client = SftpGateway._client

    def _wait(self, cond, then, timeout=10.0) -> None:
        deadline = time.monotonic() + timeout

        def tick() -> bool:
            if cond() or time.monotonic() > deadline:
                then()
                return False
            return True

        GLib.timeout_add(25, tick)

    def finish(self) -> None:
        SftpGateway._client = self._orig_client
        print(json.dumps(self.out, ensure_ascii=False, default=str), flush=True)
        STUB.stop()
        self.app.quit()

    def _connect_url(self, raw: str) -> None:
        dlg = self.app.window._remote_connect_dialog
        entry = _find(dlg, Gtk.Entry)
        btn = _find(dlg, Gtk.Button, lambda b: b.get_label() == "连接")
        entry.set_text(raw)
        btn.emit("clicked")

    def s0_setup(self) -> bool:
        w = self.app.window
        sections = w._menu_sections()
        doc_cmds = next(s.items for s in sections if s.title == "文档")
        edit_cmds = next(s.items for s in sections if s.title == "编辑")
        labels = [c.label for c in doc_cmds]
        self.out["single_remote_command"] = (
            "打开远程文件" in labels
            and "打开远程文件（WebDAV）…" not in labels
            and "打开 SFTP 文件…" not in labels
        )
        self.out["goto_label_clean"] = all(
            "Goto Anything" not in c.label for c in edit_cmds
        ) and any(c.label == "快速跳转…" for c in edit_cmds)
        self.out["header_button_left_of_new_tab"] = (
            w.remote_open_button.get_icon_name() == "folder-remote-symbolic"
            and w.remote_open_button.get_next_sibling() is w.new_tab_button
        )
        self.out["action_exists"] = w.lookup_action("remote-open") is not None
        # 点击头部图标走真实按钮信号
        w.remote_open_button.emit("clicked")
        GLib.timeout_add(300, self.s1_connect_dialog)
        return False

    def s1_connect_dialog(self) -> bool:
        w = self.app.window
        dlg = w._remote_connect_dialog
        self.out["connect_dialog_opened_without_config"] = (
            dlg is not None and w.cloud.config is None
        )
        # 粘贴完整 http:// 链接直接指向文件
        self._connect_url(f"{URL}/dav/root/a.md")
        self._wait(
            lambda: w._current_page() is not None
            and _text(w._current_page()).startswith("# link file"),
            self.s2_file_direct_opened,
        )
        return False

    def s2_file_direct_opened(self) -> bool:
        w = self.app.window
        self.out["http_file_direct_open"] = (
            w._current_page() is not None
            and _text(w._current_page()).startswith("# link file")
        )
        links = w.remote_links.all()
        self.out["http_config_saved"] = (
            len(links) == 1
            and links[0].scheme == "webdav"
            and links[0].server_url == f"{URL}/dav"
            and links[0].root == "root/a.md"
        )
        # 再打开统一入口，粘贴同 IP 不同路径的目录链接
        w.activate_action("win.remote-open", None)
        GLib.timeout_add(300, self.s3_dir_url)
        return False

    @staticmethod
    def _list_names(dlg) -> list[str]:
        if dlg is None:
            return []
        names = []
        ch = dlg.listbox.get_first_child()
        while ch is not None:
            e = getattr(ch, "gs_entry", None)
            if e is not None:
                names.append(e.name)
            ch = ch.get_next_sibling()
        return names

    @staticmethod
    def _saved_link_style(dlg) -> str:
        if dlg is None:
            return ""
        btn = _find(dlg, Gtk.Button, lambda b: (
            isinstance(b.get_child(), Gtk.Label)
            and b.get_child().get_attributes() is not None
        ))
        if btn is None:
            return ""
        return btn.get_child().get_attributes().to_string()

    def s3_dir_url(self) -> bool:
        style = self._saved_link_style(self.app.window._remote_connect_dialog)
        self.out["saved_link_italic_not_bold"] = (
            "style italic" in style and "weight normal" in style
        )
        self._connect_url(f"{URL}/dav/root")
        self._wait(
            lambda: "a.md" in self._list_names(self.app.window._dav_open_dialog),
            self.s4_dir_browser,
        )
        return False

    def s4_dir_browser(self) -> bool:
        w = self.app.window
        dlg = w._dav_open_dialog
        links = w.remote_links.all()
        self.out["same_ip_kept"] = (
            {link.root for link in links if link.scheme == "webdav"}
            == {"root/a.md", "root"}
        )
        self.out["http_dir_lists_file"] = "a.md" in self._list_names(dlg)
        if dlg is not None:
            dlg.close()
        # SFTP 链接直达（注入假客户端，不触真实网络）
        SftpGateway._client = lambda self: _FakeSftp()
        w.activate_action("win.remote-open", None)
        GLib.timeout_add(300, self.s5_sftp_url)
        return False

    def s5_sftp_url(self) -> bool:
        self._connect_url("sftp://cng:0000@10.42.239.35:22/Downloads")
        self._wait(
            lambda: any(link.scheme == "sftp" for link in self.app.window.remote_links.all())
            and self.app.window._dav_open_dialog is not None,
            self.s6_sftp_verified,
        )
        return False

    def s6_sftp_verified(self) -> bool:
        w = self.app.window
        links = w.remote_links.all()
        sftp = next((link for link in links if link.scheme == "sftp"), None)
        self.out["sftp_url_config_saved"] = (
            sftp is not None and sftp.host == "10.42.239.35" and sftp.root == "Downloads"
        )
        self.out["sftp_dir_browser_opened"] = w._dav_open_dialog is not None
        self.out["three_links_saved"] = len(links) == 3
        if w._dav_open_dialog is not None:
            w._dav_open_dialog.close()
        # 打开统一入口，测单条清除 + 全部清除
        w.activate_action("win.remote-open", None)
        GLib.timeout_add(300, self.s7_single_remove)
        return False

    def _saved_rows(self, dlg) -> list:
        if dlg is None:
            return []
        rows = []
        ch = dlg.listbox.get_first_child()
        while ch is not None:
            rows.append(ch)
            ch = ch.get_next_sibling()
        return rows

    def s7_single_remove(self) -> bool:
        dlg = self.app.window._remote_connect_dialog
        rows = self._saved_rows(dlg)
        self.out["connect_dialog_lists_three"] = len(rows) == 3
        if rows:
            del_btn = _find(rows[0], Gtk.Button,
                            lambda b: b.get_icon_name() == "list-remove-symbolic")
            if del_btn is not None:
                del_btn.emit("clicked")
        self.out["single_remove_ok"] = len(self.app.window.remote_links.all()) == 2
        self.out["single_remove_refreshed_ui"] = len(self._saved_rows(dlg)) == 2
        clear_btn = _find(dlg, Gtk.Button, lambda b: b.get_label() == "全部清除")
        if clear_btn is not None:
            clear_btn.emit("clicked")
        self.s8_clear_all()
        return False

    def s8_clear_all(self) -> bool:
        w = self.app.window
        dlg = w._remote_connect_dialog
        self.out["clear_all_ok"] = len(w.remote_links.all()) == 0
        self.out["clear_all_refreshed_ui"] = (
            _find(dlg, Gtk.Button, lambda b: b.get_label() == "全部清除") is None
            and len(self._saved_rows(dlg)) == 0
        )
        self.finish()
        return False

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(40000, self.finish)
        self.app.run(["gscratchpad-remote-open-test"])


if __name__ == "__main__":
    RemoteOpenGuiTest().run()
