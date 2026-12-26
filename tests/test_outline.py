"""Markdown 大纲解析单元测试（纯逻辑，不需要 GUI）。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "vendor"))

from scratchpad import markdown_render as mr  # noqa: E402
from scratchpad.outline import (  # noqa: E402
    Heading, build_outline_nodes, collapse_all_keys, parse_headings,
    parse_html_headings, plain_text, visible_outline_nodes,
)


class OutlineTestCase(unittest.TestCase):
    def test_atx_levels_and_lines(self) -> None:
        text = "# 一\n\n正文\n\n## 二\n\n###### 六\n"
        heads = parse_headings(text)
        self.assertEqual([h.level for h in heads], [1, 2, 6])
        self.assertEqual([h.line for h in heads], [1, 5, 7])
        self.assertEqual([h.index for h in heads], [0, 1, 2])
        self.assertEqual(heads[0].text, "一")

    def test_requires_space_after_hash(self) -> None:
        # CommonMark：#hashtag 不是标题，渲染器同样不会当标题
        self.assertEqual(parse_headings("#hashtag\n\n# 真标题")[0].text, "真标题")

    def test_fenced_code_ignored(self) -> None:
        text = "# 真\n\n```bash\n# 注释\n```\n\n~~~\n## 也不算\n~~~\n\n## 尾\n"
        self.assertEqual([h.text for h in parse_headings(text)], ["真", "尾"])

    def test_unclosed_fence_swallows_rest(self) -> None:
        self.assertEqual(parse_headings("# A\n\n```\n# B\n"), [Heading(0, 1, "A", 1)])

    def test_indented_code_ignored(self) -> None:
        text = "# A\n\n    # 缩进代码\n\n## B\n"
        self.assertEqual([h.text for h in parse_headings(text)], ["A", "B"])

    def test_html_comment_ignored(self) -> None:
        text = "<!--\n# 注释里的\n-->\n\n# 真标题\n"
        self.assertEqual([h.text for h in parse_headings(text)], ["真标题"])

    def test_setext(self) -> None:
        text = "一级\n===\n\n二级\n---\n"
        heads = parse_headings(text)
        self.assertEqual([(h.level, h.text, h.line) for h in heads], [(1, "一级", 1), (2, "二级", 4)])

    def test_setext_needs_paragraph_above(self) -> None:
        # 空行后的 --- 是分隔线；列表项不能被当成 setext 标题
        self.assertEqual(parse_headings("正文\n\n---\n\n- 项\n---\n"), [])
        self.assertEqual(parse_headings("- 项\n---\n"), [])

    def test_trailing_hashes_stripped(self) -> None:
        self.assertEqual(parse_headings("## 标题 ##")[0].text, "标题")
        self.assertEqual(parse_headings("# C#")[0].text, "C#")

    def test_inline_markup_removed(self) -> None:
        text = "# **粗体** 与 `code` 与 [链接](https://x.y) 与 ![图](a.png)"
        self.assertEqual(parse_headings(text)[0].text, "粗体 与 code 与 链接 与 图")
        self.assertEqual(plain_text("~~删~~ _斜_"), "删 斜")

    def test_empty_heading_placeholder(self) -> None:
        self.assertEqual(parse_headings("#\n")[0].text, "（无标题）")

    def test_empty_text(self) -> None:
        self.assertEqual(parse_headings(""), [])
        self.assertEqual(parse_headings("\n\n"), [])

    def test_matches_rendered_heading_count(self) -> None:
        """大纲条目数必须与渲染出的 h1..h6 数量一致，否则预览滚动会错位。"""
        text = (
            "# 一\n\n正文\n\n```py\n# 不是标题\n```\n\n## 二 ##\n\n### 三\n\n"
            "Setext\n------\n\n> # 引用里的标题\n\n- 列表\n\n#### 四\n"
        )
        heads = parse_headings(text)
        body = mr.render_body(text)
        self.assertEqual(body.count("<h1"), sum(1 for h in heads if h.level == 1))
        self.assertEqual(body.count("<h2"), sum(1 for h in heads if h.level == 2))
        self.assertEqual(len(heads), sum(body.count(f"<h{i}") for i in range(1, 7)))

    def test_render_marks_heading_order(self) -> None:
        body = mr.render_body("# A\n\n## B\n")
        self.assertIn('data-h="0"', body)
        self.assertIn('data-h="1"', body)
        self.assertLess(body.index('data-h="0"'), body.index('data-h="1"'))


class HtmlOutlineTestCase(unittest.TestCase):
    def test_html_headings_levels_lines_and_order(self) -> None:
        html = (
            "<html><body>\n"
            "<h1>一</h1>\n"
            "<p>正文</p>\n"
            "<h2>二 <em>强调</em></h2>\n"
            "<h3>三</h3>\n"
            "</body></html>\n"
        )
        heads = parse_html_headings(html)
        self.assertEqual([h.level for h in heads], [1, 2, 3])
        self.assertEqual([h.line for h in heads], [2, 4, 5])
        self.assertEqual([h.index for h in heads], [0, 1, 2])
        self.assertEqual([h.text for h in heads], ["一", "二 强调", "三"])

    def test_html_skips_script_style_comment(self) -> None:
        html = (
            "<script><h1>假标题</h1></script>\n"
            "<style>/* <h2>假标题</h2> */</style>\n"
            "<!-- <h3>假标题</h3> -->\n"
            "<h1>真标题</h1>\n"
        )
        heads = parse_html_headings(html)
        self.assertEqual([h.text for h in heads], ["真标题"])
        self.assertEqual(heads[0].line, 4)

    def test_html_empty_heading_placeholder_and_empty_text(self) -> None:
        self.assertEqual(parse_html_headings("<h1></h1>")[0].text, "（无标题）")
        self.assertEqual(parse_html_headings(""), [])
        self.assertEqual(parse_html_headings("<p>没有标题</p>"), [])


class OutlineFoldTestCase(unittest.TestCase):
    """大纲树折叠纯逻辑（与两处视图共用）。"""

    def setUp(self) -> None:
        self.headings = parse_headings(
            "# 一\n\n## 二\n\n### 三\n\n## 二\n\n#### 四\n\n# 五\n\n## 六\n"
        )
        self.nodes = build_outline_nodes(self.headings)

    def test_tree_depth_and_children(self) -> None:
        self.assertEqual([n.depth for n in self.nodes], [0, 1, 2, 1, 2, 0, 1])
        self.assertEqual(
            [n.has_children for n in self.nodes],
            [True, True, False, True, False, True, False],
        )

    def test_keys_stable_with_duplicate_titles(self) -> None:
        # 两个「## 二」同级同名，但 sibling 序号不同，key 不冲突
        self.assertEqual(len({n.key for n in self.nodes}), len(self.nodes))
        self.assertEqual(self.nodes[1].key[:-1], self.nodes[0].key)
        self.assertEqual(self.nodes[2].key[:-1], self.nodes[1].key)
        self.assertEqual(self.nodes[4].key[:-1], self.nodes[3].key)
        self.assertEqual(self.nodes[6].key[:-1], self.nodes[5].key)

    def test_collapse_node_hides_only_descendants(self) -> None:
        collapsed = {self.nodes[1].key}
        visible = visible_outline_nodes(self.nodes, collapsed)
        self.assertEqual([n.heading.text for n in visible], ["一", "二", "二", "四", "五", "六"])

    def test_collapse_all_keeps_only_top_level(self) -> None:
        collapsed = collapse_all_keys(self.nodes)
        self.assertEqual(
            [n.heading.text for n in visible_outline_nodes(self.nodes, collapsed)],
            ["一", "五"],
        )
        # 展开某个顶层后，其直接子标题可见但孙标题仍折叠
        collapsed.discard(self.nodes[0].key)
        self.assertEqual(
            [n.heading.text for n in visible_outline_nodes(self.nodes, collapsed)],
            ["一", "二", "二", "五"],
        )

    def test_expand_all_shows_everything(self) -> None:
        self.assertEqual(
            [n.heading.text for n in visible_outline_nodes(self.nodes, set())],
            [h.text for h in self.headings],
        )

    def test_empty_and_flat(self) -> None:
        self.assertEqual(build_outline_nodes([]), [])
        self.assertEqual(collapse_all_keys(build_outline_nodes([])), set())
        flat = build_outline_nodes(parse_headings("# A\n\n# B\n"))
        self.assertEqual(collapse_all_keys(flat), set())
        self.assertEqual(len(visible_outline_nodes(flat, set())), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
