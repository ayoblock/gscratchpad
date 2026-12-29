"""远程连接列表纯逻辑单测（1.18.47）。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))
_TMP = Path(tempfile.mkdtemp(prefix="gs-remote-links-"))
os.environ["XDG_DATA_HOME"] = str(_TMP)

from scratchpad import remote_links  # noqa: E402


class _Store:
    def __init__(self) -> None:
        self.meta: dict[str, str] = {}

    def get_meta(self, key, default=""):
        return self.meta.get(key, default)

    def set_meta(self, key, value, wait=False):
        self.meta[key] = value


class RemoteLinksTest(unittest.TestCase):
    def setUp(self) -> None:
        self.store = _Store()
        self.reg = remote_links.RemoteLinkStore(self.store)

    def test_add_and_display_mask(self):
        link = self.reg.add(
            "webdav", "dav://admin:123456@10.42.239.39:5244/dav/backups/zibsolk",
            server_url="http://10.42.239.39:5244/dav", root="backups/zibsolk",
            username="admin", password="123456",
        )
        self.assertEqual(link.password, "123456")
        self.assertNotIn("123456", link.display)
        self.assertIn("admin@", link.display)
        self.assertNotIn("123456", link.url)
        # 落盘不含明文口令（url 已脱敏，password 加密）
        raw = self.store.get_meta(remote_links.RemoteLinkStore.META_KEY)
        self.assertNotIn("123456", raw)
        self.assertEqual(self.reg.get(link.id).password, "123456")

    def test_same_ip_different_paths_kept(self):
        a = self.reg.add(
            "webdav", "http://10.42.239.39:5244/dav/root",
            server_url="http://10.42.239.39:5244/dav", root="root",
            username="admin", password="p",
        )
        b = self.reg.add(
            "webdav", "http://10.42.239.39:5244/dav/root/a.md",
            server_url="http://10.42.239.39:5244/dav", root="root/a.md",
            username="admin", password="p",
        )
        self.assertNotEqual(a.id, b.id)
        self.assertEqual(len(self.reg.all()), 2)

    def test_same_key_updates_credentials(self):
        a = self.reg.add(
            "sftp", "sftp://cng:old@10.42.239.35:22/Downloads",
            host="10.42.239.35", port=22, root="Downloads",
            username="cng", password="old",
        )
        b = self.reg.add(
            "sftp", "sftp://cng:new@10.42.239.35:22/Downloads",
            host="10.42.239.35", port=22, root="Downloads",
            username="cng", password="new",
        )
        self.assertEqual(a.id, b.id)
        self.assertEqual(len(self.reg.all()), 1)
        self.assertEqual(self.reg.all()[0].password, "new")

    def test_remove_and_clear(self):
        a = self.reg.add("webdav", "http://h/dav/a", server_url="http://h/dav", root="a")
        self.reg.add("webdav", "http://h/dav/b", server_url="http://h/dav", root="b")
        self.reg.remove(a.id)
        self.assertEqual([x.root for x in self.reg.all()], ["b"])
        self.reg.clear()
        self.assertEqual(self.reg.all(), [])
        self.assertEqual(self.store.get_meta(remote_links.RemoteLinkStore.META_KEY), "[]")

    def test_gateway_types(self):
        d = self.reg.add("webdav", "http://h/dav/a", server_url="http://h/dav", root="a")
        s = self.reg.add("sftp", "sftp://cng@10.0.0.1:22/Downloads",
                         host="10.0.0.1", port=22, root="Downloads")
        from scratchpad.dav_direct import WebDavGateway
        from scratchpad.sftp_direct import SftpGateway

        self.assertIsInstance(d.gateway(), WebDavGateway)
        self.assertIsInstance(s.gateway(), SftpGateway)


if __name__ == "__main__":
    unittest.main()
