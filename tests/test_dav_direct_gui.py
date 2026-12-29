"""WebDAV 远程直编端到端 GUI 测试（1.18.44）。

用法：/usr/bin/python3 tests/test_dav_direct_gui.py
输出 JSON（ensure_ascii=False），全部断言键为 true 即通过。

用 tests.test_dav_direct.DavStub 起本地 WebDAV 服务，覆盖真实动作路径：
1. win.dav-open 浏览目录并打开远程文件 → 缓存关联 + 登记表；
2. 编辑 → win.save-file → If-Match 上传成功；
3. 远端被他人更新后再次保存 → 412 → 冲突弹框 → 覆盖远端。
"""

from __future__ import annotations

import json
import os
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

from gi.repository import Gio, GLib  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.dav_client import WebDavConfig  # noqa: E402
from test_dav_direct import DavStub  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-davgui-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")

STUB = DavStub()
URL = STUB.start()
STUB.files["/root/a.md"] = b"# remote\nold line\n"
STUB.etags["/root/a.md"] = "v1"


def _text(page) -> str:
    b = page.buffer
    return b.get_text(b.get_start_iter(), b.get_end_iter(), False)


class DavDirectGuiTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict = {}
        self.page = None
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
        print(json.dumps(self.out, ensure_ascii=False, default=str), flush=True)
        STUB.stop()
        self.app.quit()

    def s0_setup(self) -> bool:
        w = self.app.window
        w.cloud.save_config(WebDavConfig(URL, "root", "", ""), None, "KEEP_BOTH")
        self.out["action_exists"] = w.lookup_action("dav-open") is not None
        w.activate_action("win.dav-open", None)
        GLib.timeout_add(300, self.s1_choose_file)
        return False

    def s1_choose_file(self) -> bool:
        w = self.app.window
        dlg = w._dav_open_dialog
        self.out["browser_opened"] = dlg is not None
        rows = []
        ch = dlg.listbox.get_first_child()
        while ch is not None:
            rows.append(ch)
            ch = ch.get_next_sibling()
        entries = [getattr(r, "gs_entry", None) for r in rows]
        names = [e.name for e in entries if e is not None]
        self.out["lists_remote_file"] = "a.md" in names
        self.out["lists_subdir"] = any(e.is_dir for e in entries if e is not None)
        target = next((r for r, e in zip(rows, entries)
                       if e is not None and e.name == "a.md"), None)
        dlg.listbox.emit("row-activated", target)
        self._wait(lambda: w._current_page() is not None and _text(w._current_page()).startswith("# remote"),
                   self.s2_verify_opened)
        return False

    def s2_verify_opened(self) -> bool:
        w = self.app.window
        page = w._current_page()
        self.out["remote_content_loaded"] = _text(page) == "# remote\nold line\n"
        self.doc_id = page.doc_id
        binding = w.remote_registry.get(self.doc_id)
        self.out["binding_registered"] = binding is not None and binding.remote_path == "a.md"
        self.out["binding_etag"] = binding.etag == "v1" if binding else False
        # 编辑并 Ctrl+S
        page.buffer.set_text("# remote\nnew local line\n")
        w.activate_action("win.save-file", None)
        self._wait(
            lambda: STUB.files.get("/root/a.md") == b"# remote\nnew local line\n"
            and w.remote_registry.get(self.doc_id) is not None
            and w.remote_registry.get(self.doc_id).etag != "v1",
            self.s3_verify_upload,
        )
        return False

    def s3_verify_upload(self) -> bool:
        w = self.app.window
        self.out["upload_ok"] = STUB.files.get("/root/a.md") == b"# remote\nnew local line\n"
        b = w.remote_registry.get(self.doc_id)
        self.out["etag_updated"] = b is not None and b.etag != "v1"
        # 模拟远端他人修改
        STUB.files["/root/a.md"] = b"# remote\nother user line\n"
        STUB.etags["/root/a.md"] = "v99"
        w._current_page().buffer.set_text("# remote\nmine again\n")
        w.activate_action("win.save-file", None)
        self._wait(lambda: w._dav_conflict_dialog is not None, self.s4_verify_conflict)
        return False

    def s4_verify_conflict(self) -> bool:
        w = self.app.window
        dlg = w._dav_conflict_dialog
        self.out["conflict_dialog"] = dlg is not None
        self.out["remote_not_overwritten"] = STUB.files["/root/a.md"] == b"# remote\nother user line\n"
        dlg.emit("response", "overwrite")
        self._wait(lambda: STUB.files.get("/root/a.md") == b"# remote\nmine again\n",
                   self.s5_verify_overwrite)
        return False

    def s5_verify_overwrite(self) -> None:
        self.out["overwrite_ok"] = STUB.files.get("/root/a.md") == b"# remote\nmine again\n"
        self.app.window.close()
        self.finish()

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(40000, self.finish)
        self.app.run(["gscratchpad-dav-direct-test"])


if __name__ == "__main__":
    DavDirectGuiTest().run()
