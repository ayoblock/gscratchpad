"""文档保存编码与换行属性（1.18.48）。

GtkTextBuffer 内部统一以 Unicode str + LF 表示文本，编码与换行符只在读盘 /
写盘层生效。每个文档可在 meta 中保存 ``DocEncoding``：字符集、BOM、换行符。
写盘按该属性编码，读盘探测并继承原属性，保证 UTF-8 / UTF-16 / GBK 互换与
CRLF / LF 转换后往返无损。
"""

from __future__ import annotations

from dataclasses import dataclass

CHARSETS = ("UTF-8", "UTF-16", "GBK")
LINE_ENDINGS = ("LF", "CRLF")

# 右键 / 命令面板的编码选项：(展示名, token)
# UTF-16 恒带 BOM（无 BOM 时字节序不可判定）；GBK 无 BOM；UTF-8 可选 BOM。
ENCODING_CHOICES = (
    ("UTF-8", "utf-8"),
    ("UTF-8（BOM）", "utf-8-bom"),
    ("UTF-16（BOM）", "utf-16"),
    ("GBK", "gbk"),
)
LINE_ENDING_CHOICES = (("LF（Unix）", "LF"), ("CRLF（Windows）", "CRLF"))


@dataclass(frozen=True)
class DocEncoding:
    charset: str = "UTF-8"
    bom: bool = False
    line_ending: str = "LF"

    def label(self) -> str:
        parts = [self.charset]
        if self.bom:
            parts.append("BOM")
        parts.append(self.line_ending)
        return " / ".join(parts)


def normalize_lf(text: str) -> str:
    """把 CRLF / CR 统一为 LF（编辑缓冲区内部表示）。"""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def apply_line_ending(text: str, line_ending: str) -> str:
    """按目标换行符输出文本。"""
    lf = normalize_lf(text)
    return lf.replace("\n", "\r\n") if line_ending == "CRLF" else lf


def encode(text: str, spec: DocEncoding) -> bytes:
    """按文档编码属性把文本编码为写盘字节。

    不可编码字符按 replace 处理（与 dav_codec 一致），避免 GBK 遇到生僻字
    或 emoji 时整篇保存失败。
    """
    body = apply_line_ending(text, spec.line_ending)
    charset = spec.charset.upper()
    if charset == "UTF-16":
        # 用显式 UTF-16LE + BOM，跨平台字节序确定；忽略 spec.bom（UTF-16 恒带）
        return b"\xff\xfe" + body.encode("utf-16-le", errors="replace")
    if charset == "GBK":
        return body.encode("gbk", errors="replace")
    data = body.encode("utf-8", errors="replace")
    return (b"\xef\xbb\xbf" + data) if spec.bom else data


def decode(data: bytes) -> tuple[str, DocEncoding]:
    """探测字节的编码、BOM 与换行符，返回 (LF 归一化文本, DocEncoding)。"""
    bom = False
    charset = "UTF-8"
    if data.startswith(b"\xef\xbb\xbf"):
        charset, bom, body = "UTF-8", True, data[3:]
    elif data.startswith((b"\xff\xfe", b"\xfe\xff")):
        charset, bom, body = "UTF-16", True, data
    else:
        body = data
        try:
            body.decode("utf-8", errors="strict")
            charset = "UTF-8"
        except UnicodeDecodeError:
            charset = "GBK"
    codec = {"UTF-8": "utf-8", "UTF-16": "utf-16", "GBK": "gb18030"}[charset]
    text = body.decode(codec, errors="replace")
    line_ending = "CRLF" if "\r\n" in text else "LF"
    return normalize_lf(text), DocEncoding(charset, bom, line_ending)


def from_choice(token: str, current: DocEncoding) -> DocEncoding:
    """把菜单选择的编码 token 应用到当前属性，保留换行符。"""
    t = (token or "").lower()
    if t == "utf-8":
        return DocEncoding("UTF-8", False, current.line_ending)
    if t == "utf-8-bom":
        return DocEncoding("UTF-8", True, current.line_ending)
    if t == "utf-16":
        return DocEncoding("UTF-16", True, current.line_ending)
    if t == "gbk":
        return DocEncoding("GBK", False, current.line_ending)
    return current


def with_line_ending(spec: DocEncoding, line_ending: str) -> DocEncoding:
    return DocEncoding(spec.charset, spec.bom,
                       line_ending if line_ending in LINE_ENDINGS else spec.line_ending)


def format_spec(spec: DocEncoding) -> str:
    """序列化为 meta 字符串：`charset|bom|line_ending`。"""
    return f"{spec.charset}|{1 if spec.bom else 0}|{spec.line_ending}"


def parse_spec(raw: str | None) -> DocEncoding:
    if not raw:
        return DocEncoding()
    parts = raw.split("|")
    if len(parts) != 3:
        return DocEncoding()
    charset, bom_s, le = parts
    if charset not in CHARSETS or le not in LINE_ENDINGS:
        return DocEncoding()
    return DocEncoding(charset, bom_s == "1", le)
