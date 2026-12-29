"""sftp_direct.py 纯逻辑单测（1.18.44）：URL 解析、版本比对、网关与配置持久化。"""

import os
import stat
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("XDG_DATA_HOME", tempfile.mkdtemp(prefix="gs-sftp-unit-"))

from scratchpad import dav_secret, sftp_direct  # noqa: E402


class FakeAttrs:
    def __init__(self, filename="", size=0, mtime=100.0, is_dir=False):
        self.filename = filename
        self.st_size = size
        self.st_mtime = mtime
        self.st_mode = (stat.S_IFDIR | 0o755) if is_dir else (stat.S_IFREG | 0o644)


class FakeSftpClient:
    def __init__(self):
        self.files = {"Downloads/a.md": b"# remote\n", "Downloads/sub/": None}
        self.attrs = {
            "Downloads/a.md": FakeAttrs("a.md", 9, 100.0),
            "Downloads/sub": FakeAttrs("sub", 0, 100.0, is_dir=True),
        }
        self.listdir_log = []

    def stat(self, path):
        if path in self.files:
            return self.attrs[path]
        raise FileNotFoundError(path)

    def listdir_attr(self, path):
        self.listdir_log.append(path)
        prefix = path.rstrip("/") + "/"
        out = []
        for full, attrs in self.attrs.items():
            if full.startswith(prefix) and "/" not in full[len(prefix):].rstrip("/"):
                a = FakeAttrs(full.rsplit("/", 1)[-1], attrs.st_size,
                              attrs.st_mtime, attrs.st_mode & stat.S_IFDIR != 0)
                out.append(a)
        return out

    def open(self, path, mode):
        client = self
        p = path

        class Handle:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def read(self):
                return client.files[p]

            def write(self, data):
                client.files[p] = data
                client.attrs[p] = FakeAttrs(p.rsplit("/", 1)[-1], len(data), 200.0)

        return Handle()

    def close(self):
        pass


class TestParseSftpUrl(unittest.TestCase):
    def test_完整链接(self):
        p = sftp_direct.parse_sftp_url("sftp://cng:0000@10.42.239.35:22/Downloads")
        self.assertEqual(p.host, "10.42.239.35")
        self.assertEqual(p.port, 22)
        self.assertEqual(p.username, "cng")
        self.assertEqual(p.password, "0000")
        self.assertEqual(p.root, "Downloads")

    def test_默认端口与特殊字符(self):
        p = sftp_direct.parse_sftp_url("sftp://u%40x:p%3A1@host.example/a/b%20c")
        self.assertEqual(p.port, 22)
        self.assertEqual(p.username, "u@x")
        self.assertEqual(p.password, "p:1")
        self.assertEqual(p.root, "a/b c")

    def test_非sftp返回_none(self):
        self.assertIsNone(sftp_direct.parse_sftp_url("dav://admin:123@host/dav"))
        self.assertIsNone(sftp_direct.parse_sftp_url(""))


class TestVersion(unittest.TestCase):
    def test_version_of与is_dir(self):
        f = FakeAttrs("a.md", 12, 1234.5)
        d = FakeAttrs("sub", 0, 1234.5, is_dir=True)
        self.assertEqual(sftp_direct.version_of(f), "1234.5:12")
        self.assertTrue(sftp_direct.is_dir_attr(d))
        self.assertFalse(sftp_direct.is_dir_attr(f))


class TestSftpGateway(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSftpClient()
        self.gw = sftp_direct.SftpGateway(
            sftp_direct.SftpProfile("10.42.239.35", 22, "cng", "0000", "Downloads")
        )
        self.gw._sftp = self.fake

    def tearDown(self):
        self.gw.close()

    def test_list含目录(self):
        entries = self.gw.list("", include_dirs=True)
        self.assertEqual({e.name for e in entries}, {"a.md", "sub"})
        self.assertTrue(next(e for e in entries if e.name == "sub").is_dir)
        self.assertEqual(len(self.gw.list("")), 1)  # 默认不含目录

    def test_get与stat(self):
        self.assertEqual(self.gw.get("a.md"), b"# remote\n")
        self.assertEqual(self.gw.stat("a.md").etag, "100.0:9")

    def test_put带版本比对成功(self):
        new = self.gw.put("a.md", b"# new\n", "100.0:9")
        self.assertEqual(self.fake.files["Downloads/a.md"], b"# new\n")
        self.assertEqual(new, "200.0:6")

    def test_put版本冲突抛异常(self):
        with self.assertRaises(sftp_direct.SftpConflictException):
            self.gw.put("a.md", b"# other\n", "stale")
        self.assertEqual(self.fake.files["Downloads/a.md"], b"# remote\n")

    def test_put强制覆盖(self):
        self.gw.put("a.md", b"# force\n", None)
        self.assertEqual(self.fake.files["Downloads/a.md"], b"# force\n")

    def test_与download_upload_remote协作(self):
        from scratchpad import dav_direct

        cache = Path(tempfile.mkdtemp()) / "a.md"
        b = dav_direct.download_remote(self.gw, "a.md", cache, scheme="sftp")
        self.assertEqual(b.etag, "100.0:9")
        self.assertEqual(b.scheme, "sftp")
        self.assertEqual(cache.read_bytes(), b"# remote\n")
        new = dav_direct.upload_remote(self.gw, "a.md", b"# edited\n", b.etag)
        self.assertEqual(new, "200.0:9")


class TestSftpRegistry(unittest.TestCase):
    def test_密码加密持久化(self):
        class FakeStore:
            def __init__(self):
                self.meta = {}

            def get_meta(self, k, d=""):
                return self.meta.get(k, d)

            def set_meta(self, k, v, wait=False):
                self.meta[k] = v

        store = FakeStore()
        reg = sftp_direct.SftpRegistry(store)
        self.assertIsNone(reg.profile)
        p = sftp_direct.SftpProfile("10.42.239.35", 22, "cng", "0000", "Downloads")
        reg.save(p)
        raw = store.get_meta(sftp_direct.SftpRegistry.META_KEY)
        self.assertNotIn("0000", raw)
        self.assertEqual(dav_secret.decrypt(__import__("json").loads(raw)["password"]), "0000")
        reg2 = sftp_direct.SftpRegistry(store)
        self.assertEqual(reg2.profile.password, "0000")
        self.assertEqual(reg2.profile.root, "Downloads")


if __name__ == "__main__":
    unittest.main()
