"""格式注册表与代码高亮纯逻辑测试（1.18.35）。"""
import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "vendor"))

from scratchpad import formats, markdown_render  # noqa: E402


class TestFormats(unittest.TestCase):
    def test_core_formats_present(self):
        for fmt in ("txt", "md", "html", "xml", "kml", "json", "py", "sh",
                    "css", "js", "ts", "yaml", "toml", "c", "cpp", "rs",
                    "go", "java", "sql", "ini", "csv", "tex"):
            self.assertIn(fmt, formats.FORMAT_META)

    def test_fmt_for_path_key_formats(self):
        cases = {
            "a.xml": "xml", "a.kml": "kml", "a.json": "json",
            "a.py": "py", "a.sh": "sh", "a.bash": "sh", "a.zsh": "sh",
            "a.md": "md", "a.html": "html", "a.txt": "txt",
            "a.svg": "xml", "a.yaml": "yaml", "a.yml": "yaml",
            "a.rs": "rs", "a.ts": "ts", "a.cpp": "cpp",
            "Makefile": "txt", "a.bin": "txt",
        }
        for name, expected in cases.items():
            self.assertEqual(formats.fmt_for_path(name), expected, name)
        self.assertEqual(formats.fmt_for_path(Path("/tmp/x/A.JSON")), "json")

    def test_kml_uses_xml_lang_and_lexer(self):
        self.assertEqual(formats.lang_for_format("kml"), "xml")
        self.assertEqual(formats.lexer_for_format("kml"), "xml")

    def test_lexers_available_in_pygments(self):
        from pygments.lexers import get_lexer_by_name
        from pygments.util import ClassNotFound
        for fmt, lexer in formats.FORMAT_LEXERS.items():
            if lexer is None:
                continue
            try:
                get_lexer_by_name(lexer)
            except ClassNotFound:
                self.fail(f"format {fmt} 的 lexer {lexer} 不存在")

    def test_langs_consistent_with_registery(self):
        for ext, fmt in formats.EXT_TO_FORMAT.items():
            lang = formats.lang_for_format(fmt)
            self.assertIsInstance(lang, str)
            # 有扩展名映射的格式必须在 FORMAT_ORDER 内
            self.assertIn(fmt, formats.FORMAT_ORDER)

    def test_menu_sections_cover_all_formats(self):
        all_in_menu = [f for _, fmts in formats.FORMAT_MENU_SECTIONS for f in fmts]
        self.assertEqual(set(all_in_menu), set(formats.FORMAT_ORDER))
        self.assertEqual(len(all_in_menu), len(set(all_in_menu)))

    def test_check_sql_lists_all_formats(self):
        for fmt in formats.FORMAT_ORDER:
            self.assertIn(f"'{fmt}'", formats.FORMAT_CHECK_SQL)

    def test_render_code_highlights(self):
        html = markdown_render.render_code("def f(x):\n    return x\n", "python", dark=False)
        self.assertIn("codehilite", html)
        self.assertIn("k", html)  # Pygments 关键字高亮 span
        self.assertIn("def", html)
        self.assertIn('<body class="">', html)

    def test_render_code_unknown_lexer_falls_back(self):
        html = markdown_render.render_code("<a&b>", "no-such-lexer-xyz", dark=True)
        self.assertIn("&lt;a&amp;b&gt;", html)
        self.assertIn("preview-dark", html)


if __name__ == "__main__":
    unittest.main(verbosity=0)
