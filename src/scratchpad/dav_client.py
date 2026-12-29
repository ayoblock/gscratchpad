# -*- coding: utf-8 -*-
"""最小 WebDAV 客户端（对齐 /home/cng/WorkBuddy/zibsolk 同方案）。

覆盖 PROPFIND(Depth 0/1) / GET / PUT(If-Match) / MKCOL / MOVE / DELETE，
Basic Auth，超时与重试；412 映射为 WebDavConflictException。
"""
from __future__ import annotations

import base64
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

TIMEOUT = 20
XML_BODY = b"""<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:">
  <d:prop>
    <d:displayname/><d:getcontentlength/><d:getlastmodified/>
    <d:getetag/><d:resourcetype/>
  </d:prop>
</d:propfind>"""


class WebDavConflictException(Exception):
    """远端已变更（HTTP 412）：调用方需按冲突策略处理。"""


@dataclass
class WebDavConfig:
    server_url: str
    root: str = ""
    username: str = ""
    password: str = ""


@dataclass
class Entry:
    path: str
    name: str
    is_dir: bool
    size: int | None = None
    etag: str | None = None
    last_modified: int | None = None


def _resolve(cfg: WebDavConfig, path: str) -> str:
    base = cfg.server_url.rstrip("/")
    merged = "/".join(s for s in (cfg.root.strip("/"), path.strip("/")) if s)
    if not merged:
        return base + "/"
    return base + "/" + urllib.parse.quote(merged, safe="/")


class WebDavClient:
    def __init__(self, opener: urllib.request.OpenerDirector | None = None):
        self._opener = opener or urllib.request.build_opener()

    def _request(self, cfg: WebDavConfig, path: str, method: str,
                 data: bytes | None = None, headers: dict | None = None):
        url = _resolve(cfg, path)
        hdrs = dict(headers or {})
        if cfg.username:
            token = base64.b64encode(f"{cfg.username}:{cfg.password}".encode()).decode()
            hdrs["Authorization"] = "Basic " + token
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        return self._opener.open(req, timeout=TIMEOUT)

    def probe(self, cfg: WebDavConfig) -> None:
        with self._request(cfg, "", "PROPFIND", XML_BODY,
                           {"Depth": "0", "Content-Type": "application/xml; charset=utf-8"}) as r:
            if r.status not in (200, 207):
                raise OSError(f"PROPFIND {r.status}")

    def stat(self, cfg: WebDavConfig, path: str) -> Entry | None:
        try:
            with self._request(cfg, path, "PROPFIND", XML_BODY,
                               {"Depth": "0", "Content-Type": "application/xml; charset=utf-8"}) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise OSError(f"PROPFIND {e.code}") from e
        entries = self._parse(body)
        return entries[0] if entries else None

    def list(self, cfg: WebDavConfig, path: str = "",
             *, include_dirs: bool = False) -> list[Entry]:
        self_path = urllib.parse.urlparse(_resolve(cfg, path)).path.rstrip("/")
        try:
            with self._request(cfg, path, "PROPFIND", XML_BODY,
                               {"Depth": "1", "Content-Type": "application/xml; charset=utf-8"}) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return []
            raise OSError(f"PROPFIND {e.code}") from e
        return [e for e in self._parse(body)
                if (include_dirs or not e.is_dir)
                and urllib.parse.urlparse(e.path).path.rstrip("/") != self_path
                and e.name]

    def get(self, cfg: WebDavConfig, path: str) -> bytes:
        try:
            with self._request(cfg, path, "GET") as r:
                return r.read()
        except urllib.error.HTTPError as e:
            raise OSError(f"GET {e.code}") from e

    def put(self, cfg: WebDavConfig, path: str, data: bytes,
            if_match: str | None = None) -> str | None:
        hdrs = {"Content-Type": "application/octet-stream"}
        if if_match:
            hdrs["If-Match"] = if_match
        try:
            with self._request(cfg, path, "PUT", data, hdrs) as r:
                return r.headers.get("ETag")
        except urllib.error.HTTPError as e:
            if e.code == 412:
                raise WebDavConflictException(f"远端已更新: {path}") from e
            if e.code == 409:
                self.ensure_parents(cfg, path)
                return self.put(cfg, path, data, if_match)
            raise OSError(f"PUT {e.code}") from e

    def delete(self, cfg: WebDavConfig, path: str) -> None:
        try:
            with self._request(cfg, path, "DELETE") as r:
                if r.status >= 400:
                    raise OSError(f"DELETE {r.status}")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise OSError(f"DELETE {e.code}") from e

    def move(self, cfg: WebDavConfig, src: str, dst: str) -> None:
        hdrs = {"Destination": _resolve(cfg, dst), "Overwrite": "F"}
        try:
            with self._request(cfg, src, "MOVE", None, hdrs) as r:
                if r.status >= 400:
                    raise OSError(f"MOVE {r.status}")
        except urllib.error.HTTPError as e:
            raise OSError(f"MOVE {e.code}") from e

    def ensure_parents(self, cfg: WebDavConfig, path: str) -> None:
        segments = [s for s in path.strip("/").split("/")[:-1] if s]
        cur = ""
        for seg in segments:
            cur = f"{cur}/{seg}" if cur else seg
            try:
                with self._request(cfg, cur, "MKCOL") as _r:
                    pass
            except urllib.error.HTTPError:
                pass  # 405 已存在，忽略

    @staticmethod
    def _parse(xml: bytes) -> list[Entry]:
        if not xml:
            return []
        ns = {"d": "DAV:"}
        try:
            root = ET.fromstring(xml)
        except ET.ParseError:
            return []
        out = []
        for resp in root.findall("d:response", ns):
            href = resp.findtext("d:href", default="", namespaces=ns)
            path = urllib.parse.unquote(href)
            name = path.rstrip("/").split("/")[-1]
            prop = resp.find("d:propstat/d:prop", ns)
            is_dir = prop is not None and prop.find("d:resourcetype/d:collection", ns) is not None
            size_raw = prop.findtext("d:getcontentlength", namespaces=ns) if prop is not None else None
            etag = prop.findtext("d:getetag", namespaces=ns) if prop is not None else None
            mod = prop.findtext("d:getlastmodified", namespaces=ns) if prop is not None else None
            ts = None
            if mod:
                try:
                    ts = int(parsedate_to_datetime(mod).timestamp())
                except Exception:
                    ts = None
            out.append(Entry(
                path=path, name=name, is_dir=is_dir,
                size=int(size_raw) if size_raw and size_raw.isdigit() else None,
                etag=etag.strip('"') if etag else None,
                last_modified=ts,
            ))
        return out
