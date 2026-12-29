"""dav_direct.py 远程直编纯逻辑单测（1.18.44）。

自带最小本地 WebDAV stub（PROPFIND Depth 0/1 + GET + PUT/If-Match），
覆盖下载、上传、ETag 冲突、缓存路径、登记表持久化与编码解码。
"""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

os.environ.setdefault("XDG_DATA_HOME", tempfile.mkdtemp(prefix="gs-dav-direct-"))

from scratchpad import dav_direct, paths  # noqa: E402
from scratchpad.dav_client import WebDavClient, WebDavConfig  # noqa: E402


class DavStub:
    """内存态 WebDAV 服务器，支持单文件与一层目录。"""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.etags: dict[str, str] = {}
        self.conflict_on_put = False
        self._server = None
        self._thread = None

    def start(self):
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def _path(self):
                return unquote(urlparse(self.path).path)

            def _etag(self, p):
                return '"' + stub.etags.get(p, "v1") + '"'

            def do_PROPFIND(self):
                p = self._path()
                depth = self.headers.get("Depth", "1")
                body = ['<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">']
                if depth == "0":
                    items = [p] if p in stub.files else []
                else:
                    prefix = p.rstrip("/") + "/"
                    items = [k for k in stub.files if k.startswith(prefix)]
                    # 补一个虚拟子目录以便浏览器列表可测
                    body.append(
                        '<d:response><d:href>' + prefix + 'sub/</d:href>'
                        '<d:propstat><d:prop><d:displayname>sub</d:displayname>'
                        '<d:resourcetype><d:collection/></d:resourcetype>'
                        '</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat>'
                        '</d:response>'
                    )
                for item in items:
                    data = stub.files.get(item, b"")
                    body.append(
                        '<d:response><d:href>' + item + '</d:href>'
                        '<d:propstat><d:prop>'
                        '<d:displayname>' + item.rsplit("/", 1)[-1] + '</d:displayname>'
                        '<d:getcontentlength>' + str(len(data)) + '</d:getcontentlength>'
                        '<d:getetag>' + self._etag(item) + '</d:getetag>'
                        '<d:resourcetype/>'
                        '</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat>'
                        '</d:response>'
                    )
                body.append("</d:multistatus>")
                payload = "".join(body).encode("utf-8")
                self.send_response(207)
                self.send_header("Content-Type", "application/xml")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self):
                p = self._path()
                if p not in stub.files:
                    self.send_error(404)
                    return
                data = stub.files[p]
                self.send_response(200)
                self.send_header("ETag", self._etag(p))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_PUT(self):
                p = self._path()
                length = int(self.headers.get("Content-Length", "0"))
                data = self.rfile.read(length)
                if_match = (self.headers.get("If-Match") or "").strip('" ')
                if stub.conflict_on_put or (
                    if_match and if_match != stub.etags.get(p)
                ):
                    self.send_error(412)
                    return
                stub.files[p] = data
                new_tag = "v%d" % (len(stub.etags) + 1)
                stub.etags[p] = new_tag
                self.send_response(201)
                self.send_header("ETag", '"' + new_tag + '"')
                self.send_header("Content-Length", "0")
                self.end_headers()

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return f"http://127.0.0.1:{self._server.server_port}"

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()


class TestDavDirect(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stub = DavStub()
        cls.url = cls.stub.start()

    @classmethod
    def tearDownClass(cls):
        cls.stub.stop()

    def setUp(self):
        self.stub.files.clear()
        self.stub.etags.clear()
        self.stub.conflict_on_put = False
        self.cfg = WebDavConfig(self.url, "root", "", "")
        self.client = WebDavClient()
        self.tmp = Path(tempfile.mkdtemp(prefix="gs-dav-unit-"))

    def test_cache_path_隔离且保留扩展名(self):
        a = dav_direct.cache_path_for(self.cfg, "a/b.md")
        b = dav_direct.cache_path_for(self.cfg, "a/b.txt")
        c = dav_direct.cache_path_for(WebDavConfig(self.url, "other", "", ""), "a/b.md")
        self.assertEqual(a.name, "b.md")
        self.assertNotEqual(a.parent, b.parent)
        self.assertNotEqual(a.parent, c.parent)

    def test_decode_bytes(self):
        self.assertEqual(dav_direct.decode_bytes("中文".encode("utf-8")), "中文")
        self.assertEqual(dav_direct.decode_bytes("中文".encode("gb18030")), "中文")

    def test_parse_dav_url_完整链接(self):
        cfg = dav_direct.parse_dav_url(
            "dav://admin:123456@10.42.239.39:5244/dav/backups/backups/zibsolk"
        )
        self.assertIsNotNone(cfg)
        self.assertEqual(cfg.server_url, "http://10.42.239.39:5244/dav")
        self.assertEqual(cfg.root, "backups/backups/zibsolk")
        self.assertEqual(cfg.username, "admin")
        self.assertEqual(cfg.password, "123456")

    def test_parse_dav_url_davs与特殊字符(self):
        cfg = dav_direct.parse_dav_url("davs://u%40x:p%3A1@dav.example.com/dav/notes")
        self.assertEqual(cfg.server_url, "https://dav.example.com/dav")
        self.assertEqual(cfg.root, "notes")
        self.assertEqual(cfg.username, "u@x")
        self.assertEqual(cfg.password, "p:1")

    def test_parse_dav_url_无凭据_http直达(self):
        cfg = dav_direct.parse_dav_url("https://dav.example.com/dav")
        self.assertIsNotNone(cfg)
        self.assertEqual(cfg.server_url, "https://dav.example.com/dav")
        self.assertEqual(cfg.root, "")
        self.assertEqual(cfg.username, "")
        cfg2 = dav_direct.parse_dav_url("dav://host/dav/notes")
        self.assertEqual(cfg2.server_url, "http://host/dav")
        self.assertEqual(cfg2.root, "notes")

    def test_parse_dav_url_非法地址返回_none(self):
        self.assertIsNone(dav_direct.parse_dav_url(""))
        self.assertIsNone(dav_direct.parse_dav_url("sftp://u:p@host/path"))
        self.assertIsNone(dav_direct.parse_dav_url("ftp://host/dav"))
        self.assertIsNone(dav_direct.parse_dav_url("dav://"))

    def test_download_and_upload(self):
        self.stub.files["/root/a.md"] = b"# hello\n"
        self.stub.etags["/root/a.md"] = "v1"
        cache = self.tmp / "a.md"
        gw = dav_direct.WebDavGateway(self.cfg)
        binding = dav_direct.download_remote(gw, "a.md", cache)
        self.assertEqual(binding.etag, "v1")
        self.assertEqual(binding.scheme, "webdav")
        self.assertEqual(cache.read_bytes(), b"# hello\n")
        new_etag = dav_direct.upload_remote(gw, "a.md", b"# changed\n", binding.etag)
        self.assertEqual(self.stub.files["/root/a.md"], b"# changed\n")
        self.assertNotEqual(new_etag, "v1")

    def test_etag冲突抛异常(self):
        self.stub.files["/root/a.md"] = b"v1"
        self.stub.etags["/root/a.md"] = "v1"
        gw = dav_direct.WebDavGateway(self.cfg)
        with self.assertRaises(dav_direct.WebDavConflictException):
            dav_direct.upload_remote(gw, "a.md", b"v2", "stale-etag")
        self.assertEqual(self.stub.files["/root/a.md"], b"v1")

    def test_强制覆盖不带_if_match(self):
        self.stub.files["/root/a.md"] = b"v1"
        self.stub.etags["/root/a.md"] = "v1"
        gw = dav_direct.WebDavGateway(self.cfg)
        dav_direct.upload_remote(gw, "a.md", b"v2", None)
        self.assertEqual(self.stub.files["/root/a.md"], b"v2")

    def test_registry_持久化(self):
        class FakeStore:
            def __init__(self):
                self.meta = {}

            def get_meta(self, key, default=""):
                return self.meta.get(key, default)

            def set_meta(self, key, value, wait=False):
                self.meta[key] = value

        store = FakeStore()
        reg = dav_direct.RemoteRegistry(store)
        self.assertEqual(len(reg), 0)
        reg.register(dav_direct.RemoteBinding(
            doc_id="d1", remote_path="a.md", cache_path="/tmp/a.md", etag="v1"
        ))
        reg2 = dav_direct.RemoteRegistry(store)
        self.assertEqual(reg2.get("d1").etag, "v1")
        reg2.update_etag("d1", "v2")
        self.assertEqual(dav_direct.RemoteRegistry(store).get("d1").etag, "v2")
        reg2.unregister("d1")
        self.assertEqual(len(dav_direct.RemoteRegistry(store)), 0)


if __name__ == "__main__":
    unittest.main()
