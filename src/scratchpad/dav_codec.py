# -*- coding: utf-8 -*-
"""文本编解码（对齐 zibsolk / Android TextCodec）：BOM 优先、严格 UTF-8、失败回退 GB18030。

解码统一成 \\n 供编辑器，编码按原始换行符回写，避免整篇 diff。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class DocText:
    text: str
    charset: str
    line_ending: str
    bom: bool


_BOMS = (
    ("UTF-8", b"\xef\xbb\xbf"),
    ("UTF-16LE", b"\xff\xfe"),
    ("UTF-16BE", b"\xfe\xff"),
)


def _sniff_bom(data: bytes) -> tuple[str | None, int, bool]:
    for charset, sig in _BOMS:
        if data.startswith(sig):
            return charset, len(sig), True
    return None, 0, False


def _strict_decode(body: bytes, charset: str = "utf-8") -> str | None:
    try:
        return body.decode(charset, errors="strict")
    except (UnicodeDecodeError, LookupError):
        return None


def decode(data: bytes) -> DocText:
    charset, offset, bom = _sniff_bom(data)
    body = data[offset:]
    if charset is not None:
        text = body.decode(charset, errors="replace")
    else:
        utf8 = _strict_decode(body, "utf-8")
        if utf8 is not None:
            text, charset = utf8, "UTF-8"
        else:
            text, charset = body.decode("gb18030", errors="replace"), "GB18030"
    line_ending = "\r\n" if "\r\n" in text else "\n"
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return DocText(normalized, charset, line_ending, bom)


def encode(text: str, doc: DocText) -> bytes:
    normalized = text.replace("\n", "\r\n") if doc.line_ending == "\r\n" else text
    body = normalized.encode(doc.charset, errors="replace")
    if not doc.bom:
        return body
    prefix = {"UTF-8": b"\xef\xbb\xbf", "UTF-16LE": b"\xff\xfe",
              "UTF-16BE": b"\xfe\xff"}.get(doc.charset.upper(), b"")
    return prefix + body
