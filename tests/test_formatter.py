"""格式化排版纯逻辑测试：XML / KML / HTML / JSON 扩展与识别。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))

from scratchpad import formatter  # noqa: E402


class FormatterTestCase(unittest.TestCase):
    def test_ext_map_covers_four_formats(self) -> None:
        self.assertEqual(formatter.format_kind_for_ext(".xml"), "xml")
        self.assertEqual(formatter.format_kind_for_ext(".kml"), "kml")
        self.assertEqual(formatter.format_kind_for_ext(".html"), "html")
        self.assertEqual(formatter.format_kind_for_ext(".json"), "json")
        self.assertEqual(formatter.format_kind_for_ext(".KML"), "kml")

    def test_kml_formats_as_xml(self) -> None:
        raw = '<?xml version="1.0" encoding="UTF-8"?>\n<kml><Document><Placemark><name>A</name></Placemark></Document></kml>'
        out = formatter.format_text(raw, "kml")
        self.assertIn("  <Document>", out)
        self.assertIn("    <Placemark>", out)
        self.assertIn("      <name>A</name>", out)
        self.assertTrue(out.startswith('<?xml version="1.0" encoding="UTF-8"?>'))

    def test_xml_html_json_still_work(self) -> None:
        self.assertEqual(
            formatter.format_text('{"a":1}', "json"), '{\n  "a": 1\n}\n'
        )
        self.assertIn("  <b>", formatter.format_text("<a><b>x</b></a>", "xml"))
        self.assertIn("<p>", formatter.format_text("<div><p>hi</p></div>", "html"))

    def test_sniff_kml_and_json(self) -> None:
        self.assertEqual(
            formatter.sniff_kind('<?xml version="1.0"?><kml><Document/></kml>'), "xml"
        )
        self.assertEqual(formatter.sniff_kind('{"a": 1}'), "json")


if __name__ == "__main__":
    unittest.main()
