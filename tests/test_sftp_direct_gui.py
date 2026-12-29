"""SFTP 远程直编端到端 GUI 测试（1.18.44）。

用法：/usr/bin/python3 tests/test_sftp_direct_gui.py
输出 JSON（ensure_ascii=False），全部断言键为 true 即通过。

走真实动作路径（win.sftp-open → 配置链接 → 浏览 → 打开 → win.save-file
→ 冲突三选一），后端用内存 FakeSftpClient 注入（不写用户真实服务器）。
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "vendor"))
os.environ["GI_TYPELIB_PATH"] = os.pathsep.join(
    [str(PROJECT / "vendor" / "gir" / "local"), "/usr/lib/x86_64-linux-gnu/girepository-1.0"]
)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
gi.require_version("WebKit", "6.0")

from gi.repository import Gio, GLib  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.sftp_direct import SftpGateway, parse_sftp_url  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-sftpgui-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")
LINK = "sftp://cng:0000@10.42.239.35:22/Downloads"


class FakeAttrs:
    def __init__(self, filename, size, mtime, is_dir=False):
        self.filename, self.st_size, self.st_mtime = filename, size, mtime
        self.st_mode = (stat.S_IFDIR | 0o755) if is_dir else (stat.S_IFREG | 0o644)


class FakeSftp:
    def __init__(self):
        self.files = {"Downloads/note.md": b"# remote\nold\n"}
        self.meta = {"Downloads/note.md": [9, 100.0]}

    def _attrs(self, p):
        size, mtime = self.meta[p]
        return FakeAttrs(p.rsplit("/", 1)[-1], size, mtime)

    def stat(self, p):
        if p not in self.files:
            raise FileNotFoundError(p)
        return self._attrs(p)

    def listdir_attr(self, p):
        prefix = p.rstrip("/") + "/"
        out = []
        for full in self.files:
            if full.startswith(prefix) and "/" not in full[len(prefix):].rstrip("/"):
                out.append(self._attrs(full))
        return out

    def open(self, p, mode):
        fake = self

        class H:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def read(self):
                return fake.files[p]

            def write(self, data):
                fake.files[p] = data
                fake.meta[p] = [len(data), fake.meta[p][1] + 1.0]

        return H()

    def close(self):
        pass


FAKE = FakeSftp()
_ORIG_CLIENT = SftpGateway._client


def _text(page):
    b = page.buffer
    return b.get_text(b.get_start_iter(), b.get_end_iter(), False)


class SftpDirectGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict = {}
        self.doc_id = None

    def _wait(self, cond, then) -> None:
        deadline = time.monotonic() + 10.0

        def tick() -> bool:
            if cond() or time.monotonic() > deadline:
                then()
                return False
            return True

        GLib.timeout_add(25, tick)

    def finish(self) -> None:
        SftpGateway._client = _ORIG_CLIENT
        print(json.dumps(self.out, ensure_ascii=False, default=str), flush=True)
        self.app.quit()

    def s0_setup(self) -> bool:
        SftpGateway._client = lambda self: FAKE  # 仅本测试运行时注入内存后端
        w = self.app.window
        self.out["action_exists"] = w.lookup_action("sftp-open") is not None
        w.activate_action("win.sftp-open", None)
        self.out["config_dialog"] = w._sftp_config_dialog is not None
        entry = w._sftp_config_dialog.get_extra_child()
        entry.set_text(LINK)
        w._sftp_config_dialog.emit("response", "ok")
        GLib.timeout_add(300, self.s1_browse)
        return False

    def s1_browse(self) -> bool:
        w = self.app.window
        self.out["profile_saved"] = (
            w.sftp_registry.profile is not None
            and w.sftp_registry.profile.host == "10.42.239.35"
            and w.sftp_registry.profile.root == "Downloads"
        )
        dlg = w._dav_open_dialog
        self.out["browser_opened"] = dlg is not None
        rows = []
        ch = dlg.listbox.get_first_child()
        while ch is not None:
            rows.append(ch)
            ch = ch.get_next_sibling()
        entries = [getattr(r, "gs_entry", None) for r in rows]
        target = next((r for r, e in zip(rows, entries)
                       if e is not None and e.name == "note.md"), None)
        self.out["lists_file"] = target is not None
        dlg.listbox.emit("row-activated", target)
        self._wait(
            lambda: w._current_page() is not None
            and _text(w._current_page()) == "# remote\nold\n",
            self.s2_verify_opened,
        )
        return False

    def s2_verify_opened(self) -> bool:
        w = self.app.window
        page = w._current_page()
        self.out["remote_content_loaded"] = _text(page) == "# remote\nold\n"
        self.doc_id = page.doc_id
        b = w.remote_registry.get(self.doc_id)
        self.out["binding_sftp"] = b is not None and b.scheme == "sftp"
        self.out["binding_etag"] = b.etag == "100.0:9" if b else False
        page.buffer.set_text("# remote\nlocal edit\n")
        w.activate_action("win.save-file", None)
        self._wait(
            lambda: FAKE.files["Downloads/note.md"] == b"# remote\nlocal edit\n"
            and w.remote_registry.get(self.doc_id).etag != "100.0:9",
            self.s3_verify_upload,
        )
        return False

    def s3_verify_upload(self) -> bool:
        w = self.app.window
        self.out["upload_ok"] = FAKE.files["Downloads/note.md"] == b"# remote\nlocal edit\n"
        # 远端被他人变更 → 412/mtime 冲突
        FAKE.files["Downloads/note.md"] = b"# remote\nother user\n"
        FAKE.meta["Downloads/note.md"] = [18, 500.0]
        w._current_page().buffer.set_text("# remote\nmine again\n")
        w.activate_action("win.save-file", None)
        self._wait(lambda: w._dav_conflict_dialog is not None, self.s4_verify_conflict)
        return False

    def s4_verify_conflict(self) -> bool:
        w = self.app.window
        self.out["conflict_dialog"] = w._dav_conflict_dialog is not None
        self.out["remote_not_overwritten"] = FAKE.files["Downloads/note.md"] == b"# remote\nother user\n"
        w._dav_conflict_dialog.emit("response", "overwrite")
        self._wait(
            lambda: FAKE.files["Downloads/note.md"] == b"# remote\nmine again\n",
            self.s5_verify_overwrite,
        )
        return False

    def s5_verify_overwrite(self) -> None:
        self.out["overwrite_ok"] = FAKE.files["Downloads/note.md"] == b"# remote\nmine again\n"
        self.app.window.close()
        self.finish()

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(40000, self.finish)
        self.app.run(["gscratchpad-sftp-direct-test"])


if __name__ == "__main__":
    SftpDirectGuiTest().run()
