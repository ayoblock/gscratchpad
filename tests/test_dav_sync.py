# -*- coding: utf-8 -*-
"""zibsolk 同方案 WebDAV 同步纯逻辑测试（内存 Fake WebDAV 端点）。

覆盖：ETag 三态基线、SHA-256 内容判等、KEEP_BOTH/REMOTE_WINS/LOCAL_WINS、
双向删除传播、XML 解析、BOM/UTF-8/GB18030 编解码、AES-256-GCM 口令与配置持久化。
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from scratchpad import dav_codec, dav_secret
from scratchpad.dav_client import Entry, WebDavClient, WebDavConfig, WebDavConflictException
from scratchpad.dav_config import SyncManager
from scratchpad.dav_sync import SyncEngine, conflict_name, digest_bytes, normalize_etag
from scratchpad.store import Store


class FakeWebDav:
    """内存 WebDAV 端点，实现 SyncEngine 所需的 list/get/put/stat/delete/move。

    files 键为完整相对路径（可含 "/"，如 "sub/a.md"）；list 按请求目录
    返回直接子项（文件 + 子目录集合项），模拟真实 PROPFIND Depth 1。
    """

    def __init__(self) -> None:
        self.files: dict[str, tuple[bytes, str]] = {}
        self._seq = 0

    def _etag(self) -> str:
        self._seq += 1
        return f"etag-{self._seq}"

    def list(self, cfg, path=""):
        prefix = path.strip("/")
        out = []
        seen_dirs: set[str] = set()
        for n, (d, e) in sorted(self.files.items()):
            if prefix:
                if not n.startswith(prefix + "/"):
                    continue
                rest = n[len(prefix) + 1:]
            else:
                rest = n
            if "/" in rest:
                dname = rest.split("/")[0]
                if dname not in seen_dirs:
                    seen_dirs.add(dname)
                    full = f"{prefix}/{dname}" if prefix else dname
                    out.append(Entry(path="/" + full, name=dname, is_dir=True))
            else:
                out.append(Entry(path="/" + n, name=rest, is_dir=False,
                                 size=len(d), etag=e, last_modified=None))
        return out

    def stat(self, cfg, path):
        n = path.strip("/")
        if n not in self.files:
            return None
        d, e = self.files[n]
        return Entry(path="/" + n, name=n, is_dir=False, size=len(d), etag=e)

    def get(self, cfg, path):
        n = path.strip("/")
        if n not in self.files:
            raise OSError("404")
        return self.files[n][0]

    def put(self, cfg, path, data, if_match=None):
        n = path.strip("/")
        cur = self.files.get(n)
        if if_match and (cur is None or normalize_etag(cur[1]) != normalize_etag(if_match)):
            raise WebDavConflictException("412")
        etag = self._etag()
        self.files[n] = (data, etag)
        return etag

    def delete(self, cfg, path):
        self.files.pop(path.strip("/"), None)

    def move(self, cfg, src, dst):
        self.files[dst.strip("/")] = self.files.pop(src.strip("/"))


class TestDavSync(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp(prefix="gsp-dav-test-")
        self.root = Path(self.td)
        self.local = self.root / "local"
        self.local.mkdir()
        self.store = Store(self.root / "data")
        self.store.open()
        self.fake = FakeWebDav()
        self.cfg = WebDavConfig("https://dav.example.com", "notes")
        self.engine = SyncEngine(self.fake, self.cfg, self.local, self.store, "KEEP_BOTH")

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.td, ignore_errors=True)

    def test_01_push_pull_and_incremental(self):
        (self.local / "a.md").write_text("本地内容", encoding="utf-8")
        r = self.engine.run()
        self.assertEqual((r.pushed, r.pulled, r.conflicts), (1, 0, 0))
        self.assertIn("a.md", self.fake.files)
        r = self.engine.run()
        self.assertEqual((r.pushed, r.pulled, r.unchanged), (0, 0, 1))
        self.fake.files["a.md"] = (b"REMOTE", self.fake._etag())
        r = self.engine.run()
        self.assertEqual((r.pulled, r.conflicts), (1, 0))
        self.assertEqual((self.local / "a.md").read_bytes(), b"REMOTE")

    def test_02_conflict_keep_both(self):
        (self.local / "a.md").write_text("LOCAL", encoding="utf-8")
        self.engine.run()
        (self.local / "a.md").write_text("LOCAL2", encoding="utf-8")
        self.fake.files["a.md"] = (b"REMOTE2", self.fake._etag())
        r = self.engine.run()
        self.assertEqual(r.conflicts, 1)
        self.assertEqual((self.local / "a.md").read_bytes(), b"REMOTE2")
        copies = [p for p in self.local.iterdir() if ".conflict-" in p.name]
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), b"LOCAL2")
        self.assertIn(copies[0].name, self.fake.files)

    def test_03_conflict_policies_and_deletes(self):
        (self.local / "b.md").write_text("L1", encoding="utf-8")
        self.engine.run()
        (self.local / "b.md").write_text("L2", encoding="utf-8")
        self.fake.files["b.md"] = (b"R2", self.fake._etag())
        r = SyncEngine(self.fake, self.cfg, self.local, self.store, "REMOTE_WINS").run()
        self.assertEqual(r.conflicts, 1)
        self.assertEqual((self.local / "b.md").read_bytes(), b"R2")
        (self.local / "b.md").unlink()
        r = self.engine.run()
        self.assertEqual(r.deleted_remote, 1)
        self.assertNotIn("b.md", self.fake.files)
        # 远端新增 → 拉取；随后远端删除 → 本地删除
        self.fake.files["c.md"] = (b"NEW", self.fake._etag())
        r = self.engine.run()
        self.assertEqual(r.pulled, 1)
        self.assertEqual((self.local / "c.md").read_bytes(), b"NEW")
        self.fake.delete(self.cfg, "c.md")
        r = self.engine.run()
        self.assertEqual(r.deleted_local, 1)
        self.assertFalse((self.local / "c.md").exists())

    def test_04_remote_wins_and_local_wins(self):
        (self.local / "x.md").write_text("L1", encoding="utf-8")
        self.engine.run()
        (self.local / "x.md").write_text("L2", encoding="utf-8")
        self.fake.files["x.md"] = (b"R2", self.fake._etag())
        r = SyncEngine(self.fake, self.cfg, self.local, self.store, "LOCAL_WINS").run()
        self.assertEqual(r.conflicts, 1)
        self.assertEqual(self.fake.files["x.md"][0], b"L2")

    def test_05_webdav_xml_parse_and_helpers(self):
        xml = b'''<?xml version="1.0"?>
        <d:multistatus xmlns:d="DAV:"><d:response>
          <d:href>/zib/a.md</d:href>
          <d:propstat><d:prop>
            <d:getcontentlength>5</d:getcontentlength>
            <d:getetag>"abc123"</d:getetag>
            <d:resourcetype/>
          </d:prop></d:propstat>
        </d:response></d:multistatus>'''
        entries = WebDavClient._parse(xml)
        self.assertEqual(len(entries), 1)
        self.assertEqual((entries[0].name, entries[0].etag, entries[0].size),
                         ("a.md", "abc123", 5))
        self.assertIn(".conflict-", conflict_name("note.md"))
        self.assertEqual(digest_bytes(b"abc"), digest_bytes(b"abc"))
        self.assertEqual(normalize_etag('W/"abc"'), "abc")

    def test_06_codec_bom_utf8_gb18030(self):
        cases = (
            (b"\xef\xbb\xbf# \xe6\xa0\x87\xe9\xa2\x98\r\n", "# 标题\n", "UTF-8", "\r\n", True),
            ("# 标题\n".encode("utf-8"), "# 标题\n", "UTF-8", "\n", False),
            ("中文内容\r\n第二行\r\n".encode("gb18030"), "中文内容\n第二行\n", "GB18030", "\r\n", False),
        )
        for raw, text, charset, ending, bom in cases:
            doc = dav_codec.decode(raw)
            self.assertEqual((doc.text, doc.charset, doc.line_ending, doc.bom),
                             (text, charset, ending, bom))
            self.assertEqual(dav_codec.encode(doc.text, doc), raw)

    def test_07_secret_and_config_persistence(self):
        old = os.environ.get("XDG_DATA_HOME")
        os.environ["XDG_DATA_HOME"] = str(self.root / "xdg")
        try:
            ct = dav_secret.encrypt("s3cr3t")
            self.assertNotIn("s3cr3t", ct)
            self.assertEqual(dav_secret.decrypt(ct), "s3cr3t")
            mgr = SyncManager(self.store)
            mgr.save_config(
                WebDavConfig("https://dav.example.com", "notes", "alice", "s3cr3t"),
                self.local, "REMOTE_WINS",
            )
            mgr2 = SyncManager(self.store)
            self.assertEqual(mgr2.config.server_url, "https://dav.example.com")
            self.assertEqual(mgr2.config.root, "notes")
            self.assertEqual(mgr2.config.username, "alice")
            self.assertEqual(mgr2.config.password, "s3cr3t")
            self.assertEqual(mgr2.local_dir, self.local)
            self.assertEqual(mgr2.policy, "REMOTE_WINS")
            raw = self.store.get_meta("webdav", "")
            self.assertNotIn("s3cr3t", raw)
            self.assertIn("AES-256-GCM", raw)
        finally:
            if old is None:
                os.environ.pop("XDG_DATA_HOME", None)
            else:
                os.environ["XDG_DATA_HOME"] = old


    def test_08_recursive_subdirs(self):
        # 本地嵌套推送：sub/a.md、deep/inner/b.md
        (self.local / "sub").mkdir()
        (self.local / "deep" / "inner").mkdir(parents=True)
        (self.local / "sub" / "a.md").write_text("SUB-A", encoding="utf-8")
        (self.local / "deep" / "inner" / "b.md").write_text("DEEP-B", encoding="utf-8")
        (self.local / "top.md").write_text("TOP", encoding="utf-8")
        r = self.engine.run()
        self.assertEqual(r.pushed, 3)
        self.assertIn("sub/a.md", self.fake.files)
        self.assertIn("deep/inner/b.md", self.fake.files)
        # 远端嵌套新增 → 递归拉取（自动建本地父目录）
        self.fake.files["out/late/c.txt"] = (b"NESTED", self.fake._etag())
        r = self.engine.run()
        self.assertEqual(r.pulled, 1)
        self.assertEqual((self.local / "out" / "late" / "c.txt").read_bytes(), b"NESTED")
        # 再次运行全部未变
        r = self.engine.run()
        self.assertEqual((r.pushed, r.pulled, r.unchanged), (0, 0, 4))
        # 本地修改嵌套文件 → 增量推送
        (self.local / "sub" / "a.md").write_text("SUB-A2", encoding="utf-8")
        r = self.engine.run()
        self.assertEqual(r.pushed, 1)
        self.assertEqual(self.fake.files["sub/a.md"][0], b"SUB-A2")
        # 远端删除嵌套文件 → 本地递归删除并清理空目录
        self.fake.delete(self.cfg, "deep/inner/b.md")
        r = self.engine.run()
        self.assertEqual(r.deleted_local, 1)
        self.assertFalse((self.local / "deep" / "inner" / "b.md").exists())
        self.assertFalse((self.local / "deep").exists())  # 空父目录被清理
        # 本地删除嵌套文件 → 远端删除
        (self.local / "out" / "late" / "c.txt").unlink()
        r = self.engine.run()
        self.assertEqual(r.deleted_remote, 1)
        self.assertNotIn("out/late/c.txt", self.fake.files)
        # 隐藏目录整枝跳过
        (self.local / ".git" / "cfg").mkdir(parents=True, exist_ok=True)
        (self.local / ".git" / "cfg" / "h.txt").write_text("H", encoding="utf-8")
        r = self.engine.run()
        self.assertEqual(r.scanned, 2)  # top.md / sub/a.md（其余随删除传播清掉基线）
        self.assertNotIn(".git/cfg/h.txt", self.fake.files)

    def test_09_recursive_conflict_keep_both(self):
        (self.local / "n").mkdir()
        (self.local / "n" / "a.md").write_text("L1", encoding="utf-8")
        self.engine.run()
        (self.local / "n" / "a.md").write_text("L2", encoding="utf-8")
        self.fake.files["n/a.md"] = (b"R2", self.fake._etag())
        r = self.engine.run()
        self.assertEqual(r.conflicts, 1)
        self.assertEqual((self.local / "n" / "a.md").read_bytes(), b"R2")
        copies = [p for p in (self.local / "n").iterdir() if ".conflict-" in p.name]
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), b"L2")
        self.assertIn(f"n/{copies[0].name}", self.fake.files)


if __name__ == "__main__":
    unittest.main()
