"""结构化格式大纲解析单测（纯逻辑，无 GTK 依赖）。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))

from scratchpad.outline import (  # noqa: E402
    OUTLINE_FORMATS, build_outline_nodes, headings_for, parse_headings,
    parse_html_headings, visible_outline_nodes,
)
from scratchpad.structured_outline import parse_structured_headings  # noqa: E402


class StructuredOutlineTest(unittest.TestCase):
    def test_xml_nesting_and_lines(self) -> None:
        text = "<root>\n  <a>\n    <b>x</b>\n  </a>\n</root>\n"
        hs = parse_structured_headings(text, "xml")
        self.assertEqual([(h.level, h.text, h.line) for h in hs],
                         [(1, "root", 1), (2, "a", 2), (3, "b", 3)])
        self.assertEqual([h.index for h in hs], [0, 1, 2])

    def test_kml_name_preferred_and_fallback(self) -> None:
        text = (
            "<kml><Document>\n"
            "  <name>我的地图</name>\n"
            "  <Placemark><name>北京</name></Placemark>\n"
            "  <Folder><description>无名称目录</description></Folder>\n"
            "</Document></kml>"
        )
        hs = parse_structured_headings(text, "kml")
        self.assertEqual([(h.level, h.text, h.line) for h in hs],
                         [(1, "我的地图", 2), (2, "北京", 3), (2, "Folder", 4)])

    def test_xml_malformed_fallback(self) -> None:
        text = "<root>\n  <a>\n    <b>x</b>\n"
        hs = parse_structured_headings(text, "xml")
        self.assertGreaterEqual(len(hs), 2)
        self.assertEqual(hs[0].text, "root")
        self.assertEqual(hs[1].text, "a")

    def test_json_key_paths_and_escaped_strings(self) -> None:
        text = (
            '{\n  "features": [{"properties": {"name": "北京 {x}"}}],\n'
            '  "count": 1\n}\n'
        )
        hs = parse_structured_headings(text, "json")
        self.assertEqual([(h.level, h.text, h.line) for h in hs], [
            (1, "features", 2),
            (3, "features[0].properties", 2),
            (4, "features[0].properties.name", 2),
            (1, "count", 3),
        ])

    def test_py_classes_methods_and_triple_quotes(self) -> None:
        text = (
            '"""\ndef fake():\n    pass\n"""\n'
            "# def commented():\n"
            "class A:\n    def m(self):\n        pass\n"
            "def top():\n    pass\n"
        )
        hs = parse_structured_headings(text, "py")
        self.assertEqual([(h.level, h.text, h.line) for h in hs], [
            (1, "class A", 6), (2, "def m", 7), (1, "def top", 9),
        ])

    def test_sh_functions(self) -> None:
        text = "#!/bin/sh\n# comment() { }\nfunction greet() {\n  echo hi\n}\nrun() {\n  :\n}\n"
        hs = parse_structured_headings(text, "sh")
        self.assertEqual([(h.level, h.text, h.line) for h in hs],
                         [(1, "greet()", 3), (1, "run()", 6)])

    def test_yaml_toml_ini(self) -> None:
        y = "name: demo\n# hidden: 1\nserver:\n  port: 80\n  - item: 1\n"
        self.assertEqual([(h.level, h.text, h.line) for h in parse_structured_headings(y, "yaml")],
                         [(1, "name", 1), (1, "server", 3), (2, "port", 4)])
        t = 'title = "x"\n[owner]\nname = "a"\n'
        self.assertEqual([(h.level, h.text, h.line) for h in parse_structured_headings(t, "toml")],
                         [(1, "title", 1), (1, "owner", 2), (2, "name", 3)])
        ini = "top = 1\n[sec]\nkey = 2\n; c = 3\n"
        self.assertEqual([(h.level, h.text, h.line) for h in parse_structured_headings(ini, "ini")],
                         [(1, "top", 1), (1, "sec", 2), (2, "key", 3)])

    def test_unsupported_and_dispatch(self) -> None:
        self.assertEqual(parse_structured_headings("a\n", "txt"), [])
        self.assertEqual(parse_structured_headings("a\n", "csv"), [])
        self.assertIn("kml", OUTLINE_FORMATS)
        self.assertNotIn("txt", OUTLINE_FORMATS)
        self.assertEqual(headings_for("# 标题\n", "md"), parse_headings("# 标题\n"))
        self.assertEqual(headings_for("<h1>标题</h1>", "html"),
                         parse_html_headings("<h1>标题</h1>"))
        self.assertEqual(headings_for("def f():\n    pass\n", "py")[0].text, "def f")

    def test_tree_fold_compatible(self) -> None:
        text = "class A:\n    def m(self):\n        pass\n"
        nodes = build_outline_nodes(headings_for(text, "py"))
        self.assertTrue(nodes[0].has_children)
        self.assertEqual(len(visible_outline_nodes(nodes, {nodes[0].key})), 1)


if __name__ == "__main__":
    unittest.main()
