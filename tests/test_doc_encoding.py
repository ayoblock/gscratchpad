"""doc_encoding 纯逻辑单测：UTF-8/UTF-16/GBK 互换与 CRLF/LF 转换。"""

from __future__ import annotations

import unittest

from scratchpad import doc_encoding as de


class DocEncodingTest(unittest.TestCase):
    def test_default(self):
        s = de.parse_spec(None)
        self.assertEqual(s, de.DocEncoding("UTF-8", False, "LF"))
        self.assertEqual(s.label(), "UTF-8 / LF")

    def test_roundtrip_meta(self):
        for spec in (
            de.DocEncoding("UTF-8", False, "LF"),
            de.DocEncoding("UTF-8", True, "CRLF"),
            de.DocEncoding("UTF-16", True, "LF"),
            de.DocEncoding("GBK", False, "CRLF"),
        ):
            self.assertEqual(de.parse_spec(de.format_spec(spec)), spec)

    def test_parse_spec_invalid(self):
        for raw in ("", "garbage", "BIG5|0|LF", "UTF-8|0|CR", "UTF-8|yes|LF"):
            self.assertEqual(de.parse_spec(raw), de.DocEncoding())

    def test_encode_decode_utf8(self):
        text = "中文 # 标题\n第二行\n"
        for le in ("LF", "CRLF"):
            spec = de.DocEncoding("UTF-8", False, le)
            data = de.encode(text, spec)
            self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
            if le == "CRLF":
                self.assertIn(b"\r\n", data)
            else:
                self.assertNotIn(b"\r", data)
            decoded, got = de.decode(data)
            self.assertEqual(decoded, text)
            self.assertEqual(got.line_ending, le)
            self.assertEqual(got.charset, "UTF-8")
            self.assertFalse(got.bom)

    def test_encode_decode_utf8_bom(self):
        spec = de.DocEncoding("UTF-8", True, "LF")
        data = de.encode("中文", spec)
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        decoded, got = de.decode(data)
        self.assertEqual(decoded, "中文")
        self.assertTrue(got.bom)
        self.assertEqual(got.charset, "UTF-8")

    def test_encode_decode_utf16(self):
        text = "中文标题\nline2\n"
        for le in ("LF", "CRLF"):
            spec = de.DocEncoding("UTF-16", True, le)
            data = de.encode(text, spec)
            self.assertTrue(data.startswith(b"\xff\xfe"))
            decoded, got = de.decode(data)
            self.assertEqual(decoded, text)
            self.assertEqual(got.charset, "UTF-16")
            self.assertTrue(got.bom)
            self.assertEqual(got.line_ending, le)

    def test_encode_decode_gbk(self):
        text = "中文 GBK 互换\n第二行"
        spec = de.DocEncoding("GBK", False, "CRLF")
        data = de.encode(text, spec)
        self.assertIn(b"\r\n", data)
        decoded, got = de.decode(data)
        self.assertEqual(decoded, text)
        self.assertEqual(got.charset, "GBK")
        self.assertEqual(got.line_ending, "CRLF")

    def test_decode_sniff_bare_gbk(self):
        raw = "中文内容".encode("gbk")
        decoded, got = de.decode(raw)
        self.assertEqual(decoded, "中文内容")
        self.assertEqual(got.charset, "GBK")

    def test_encode_unrepresentable_char_no_crash(self):
        data = de.encode("GBK 不可表示 😀", de.DocEncoding("GBK", False, "LF"))
        self.assertIsInstance(data, bytes)
        self.assertTrue(len(data) > 0)

    def test_from_choice_preserves_line_ending(self):
        cur = de.DocEncoding("GBK", False, "CRLF")
        self.assertEqual(de.from_choice("utf-8", cur), de.DocEncoding("UTF-8", False, "CRLF"))
        self.assertEqual(de.from_choice("utf-8-bom", cur), de.DocEncoding("UTF-8", True, "CRLF"))
        self.assertEqual(de.from_choice("utf-16", cur), de.DocEncoding("UTF-16", True, "CRLF"))
        self.assertEqual(de.from_choice("gbk", cur), cur)
        self.assertEqual(de.from_choice("unknown", cur), cur)

    def test_with_line_ending(self):
        spec = de.DocEncoding("UTF-16", True, "LF")
        self.assertEqual(de.with_line_ending(spec, "CRLF"), de.DocEncoding("UTF-16", True, "CRLF"))
        self.assertEqual(de.with_line_ending(spec, "BOGUS"), spec)

    def test_apply_line_ending_normalizes_cr(self):
        self.assertEqual(de.apply_line_ending("a\r\nb\rc", "LF"), "a\nb\nc")
        self.assertEqual(de.apply_line_ending("a\r\nb\rc", "CRLF"), "a\r\nb\r\nc")


if __name__ == "__main__":
    unittest.main()
