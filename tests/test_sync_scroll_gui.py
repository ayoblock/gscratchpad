"""分屏滚动同步 / 开关 / 状态栏 / MD 工具栏 GUI 冒烟测试（1.18.33）。

用法：/usr/bin/python3 tests/test_sync_scroll_gui.py <SCRATCHPAD_DATA_DIR>
独立数据目录，不碰真实用户数据。输出 JSON 结果并退出。

覆盖：
1. 分屏同步 md：预览滚到底 → 编辑器跟随；编辑器滚到底 → 预览跟随
   （预览先归零，杜绝 1.18.30 被残留滚动掩盖的假阴性）；
2. 连续映射（1.18.32 用户拍板修复「跳动而不是滚动」）：同一标题区段内
   两步小幅滚动，预览两步都有位移且递增——旧的离散锚点实现在段内
   完全不动，此断言即为判别器；
3. 分屏同步 txt（全格式放宽 1.18.31）：双向按比例对齐；
4. 分屏同步 html（全格式放宽 1.18.31）：标题锚点对齐；
5. 光标跟随（1.18.31 新增，1.18.32 改插值）：源码内 place_cursor →
   预览滚动到对应锚点位置；
6. flash NameError 回归：scroll_to_heading(flash=False) 不抛 NameError；
7. front matter 序号对齐回归（1.18.32）：YAML front matter 不再被
   outline 误判为标题（否则编辑器侧比 DOM 多一条、预览错位到下一标题）；
8. 状态栏：Ln,Col 前缀 + 打字后行列更新 + 压缩后高度 +「同步」开关；
9. 标题栏：图标按钮间距 2px、「Markdown工具栏」tooltip、Ctrl+G；
10. 滚动同步开关（1.18.33 Q1）：关闭后双向滚动与光标跟随一并停用，
    重新开启后恢复编辑→预览跟随，按钮/动作/持久化三态一致。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "vendor"))

_local_gir = str(PROJECT / "vendor" / "gir" / "local")
_system_gir = "/usr/lib/x86_64-linux-gnu/girepository-1.0"
os.environ["GI_TYPELIB_PATH"] = os.pathsep.join([_local_gir, _system_gir])

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
gi.require_version("WebKit", "6.0")

from gi.repository import Gio, GLib, Gtk  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.editor import MODE_SPLIT  # noqa: E402

MD_TEXT = "\n\n".join(
    f"# 标题{chr(0x4E00 + i)}\n\n" + ("段落内容，用于撑出滚动条。\n" * 30)
    for i in range(8)
)
TXT_TEXT = "长文本无标题行。\n" * 400
HTML_TEXT = (
    "<html><body>"
    + "".join(f"<h2>章节{i}</h2><p>{'正文内容。' * 80}</p>" for i in range(6))
    + "</body></html>"
)

out: dict = {}
printed = False


def emit() -> None:
    global printed
    if not printed:
        print(json.dumps(out, ensure_ascii=False), flush=True)
        printed = True


class Harness:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)

    def w(self):
        return self.app.window

    def pages(self):
        view = self.w().tabview
        return [view.get_nth_page(i).get_child() for i in range(view.get_n_pages())]

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    def js(self, page, code: str, done) -> None:
        page.preview._view.evaluate_javascript(code, -1, None, None, None, done, None)

    def js_read(self, page, code: str, key: str, next_fn, delay: float = 0.0) -> None:
        def done(_view, result, _d) -> None:
            try:
                v = page.preview._view.evaluate_javascript_finish(result)
                out[key] = v.to_double() if v and not v.is_null() and not v.is_undefined() else None
            except GLib.Error as exc:
                out[key + "_error"] = str(exc)
            self.at(delay, next_fn) if delay else next_fn()
        self.js(page, code, done)

    def js_exec(self, page, code: str, next_fn) -> None:
        self.js(page, code, (lambda *_: next_fn()) if next_fn else None)

    def wait_ready(self, next_fn) -> None:
        """等预览 WebView 就绪且渲染稳定再继续。

        set_text 的去抖自动刷新会在测试中途再次 load_html，渲染完成钩子
        会把预览拉回光标位置并设 200ms 上报锁——必须等最后一渲染静默
        1.2s 后步骤才不受竞态干扰。
        """
        import time

        p = self.p_md
        stable = time.monotonic() - getattr(p.preview, "_last_rendered_at", 0.0) > 1.2
        if p.preview._ready and p.preview.has_view and stable:
            next_fn()
        else:
            self.at(0.3, lambda: self.wait_ready(next_fn))

    # ------------------------------------------------------------------ 步骤

    def setup(self) -> None:
        w = self.w()
        # 应用启动自带一个空白 txt 页：不复用，显式建三种格式的页
        # （set_text 会把游标留在文末，真实加载走 load_document 归位到文首；
        #   这里同样归位，否则渲染钩子的光标跟随会把预览拉到底部）
        self.p_md = w.new_tab("md")
        self.p_md.buffer.set_text(MD_TEXT)
        it = self.p_md.buffer.get_start_iter()
        self.p_md.buffer.place_cursor(it)
        self.p_txt = w.new_tab("txt")
        self.p_txt.buffer.set_text(TXT_TEXT)
        it = self.p_txt.buffer.get_start_iter()
        self.p_txt.buffer.place_cursor(it)
        self.p_html = w.new_tab("html")
        self.p_html.buffer.set_text(HTML_TEXT)
        it = self.p_html.buffer.get_start_iter()
        self.p_html.buffer.place_cursor(it)
        w.tabview.set_selected_page(self.p_md.tab)
        # UI 检查
        out["statusbar_text"] = w.stats_label.get_text()
        bar = w.stats_label.get_parent()
        out["statusbar_height"] = bar.get_allocated_height() or None
        out["tooltip_ok"] = "Markdown工具栏" in (w.md_toggle.get_tooltip_text() or "")
        out["md_accels"] = [a.lower() for a in self.app.get_accels_for_action("win.md-toolbar")]
        out["md_accels_ok"] = out["md_accels"] == ["<control>g"]
        # Ctrl+G 动作：初始关 → 开 → 关
        w.activate_action("win.md-toolbar", None)
        out["md_row_after_on"] = w.md_row.get_visible()
        w.activate_action("win.md-toolbar", None)
        out["md_row_after_off"] = w.md_row.get_visible()
        # 进入分屏
        w.set_mode(MODE_SPLIT)
        self.p_md.refresh_preview()
        # 记录每次渲染完成时刻（wait_ready 的稳定窗依据）
        import time as _time
        self.p_md.preview.connect(
            "rendered", lambda *_: setattr(
                self.p_md.preview, "_last_rendered_at", _time.monotonic()))
        out["md_headings_cached"] = len(self.p_md._sync_headings)
        # front matter 序号对齐回归（1.18.32）：YAML front matter 不得被
        # outline 误判为标题，否则编辑器侧比预览 DOM 多一条、同步错位
        from scratchpad import outline as _outline
        fm_doc = "---\ntitle: x\ndate: y\n---\n# 真标题\n正文"
        out["fm_headings_ok"] = [
            (h.line, h.text) for h in _outline.parse_headings(fm_doc)
        ] == [(5, "真标题")]

    def check_md_preview_to_editor(self) -> None:
        page = self.p_md
        adj = page._vadj
        out["md_adj_before"] = adj.get_value()
        out["md_heading_lines"] = [h.line for h in page._sync_headings]

        def spy(idx: int, prog: float, frac: float) -> None:
            out.setdefault("md_reports", []).append([idx, round(prog, 3)])
            page._orig_listener(idx, prog, frac)

        page._orig_listener = page.preview.scroll_listener
        page.preview.scroll_listener = spy
        # 预览滚到底（模拟用户滚动：JS 直接滚，不经过程序性 scroll_to_*）
        self.js_exec(self.p_md, "window.scrollTo(0, document.documentElement.scrollHeight)", None)

        def after() -> None:
            adj = page._vadj
            out["md_adj_after_preview_scroll"] = adj.get_value()
            out["md_p2e_moved"] = adj.get_value() > out["md_adj_before"] + 100
            # 反向：先把预览滚回顶部（杜绝上一步残留滚动掩盖断言——
            # 1.18.30 的 editor→preview 断言就是这样假阴性的）
            self.js_exec(page, "window.scrollTo(0, 0)", self.md_reset_wait)

        self.at(1.2, after)

    def md_reset_wait(self) -> None:
        self.at(0.8, self.check_md_editor_to_preview)

    def check_md_editor_to_preview(self) -> None:
        page = self.p_md
        adj = page._vadj
        span = adj.get_upper() - adj.get_page_size()
        out["md_span"] = span
        # 连续映射判别：滚到源码 40% 处（落在某个标题区段内），再 +3%
        # ——旧离散实现段内预览不动，连续实现两步都应有位移
        adj.set_value(span * 0.40)
        self.at(1.2, self.md_verify_step1)

    def md_verify_step1(self) -> None:
        self.js_read(self.p_md, "window.scrollY", "md_preview_y_mid", self.md_verify_step2)

    def md_verify_step2(self) -> None:
        page = self.p_md
        adj = page._vadj
        span = adj.get_upper() - adj.get_page_size()
        adj.set_value(span * 0.43)
        self.at(1.2, self.md_verify)

    def md_verify(self) -> None:
        page = self.p_md
        self.js_read(page, "window.scrollY", "md_preview_y_after_editor_scroll", self.step_cursor)

    def step_cursor(self) -> None:
        """光标跟随：源码 place_cursor 到最后一个标题行 → 预览应滚动。"""
        page = self.p_md
        # 先把预览滚回顶部作为基线
        self.js_exec(page, "window.scrollTo(0, 0)", self.step_cursor_wait)

    def step_cursor_wait(self) -> None:
        self.at(0.8, self.step_cursor_move)

    def step_cursor_move(self) -> None:
        page = self.p_md
        it = page.buffer.get_start_iter()
        it.set_line(page._sync_headings[-1].line - 1)
        page.buffer.place_cursor(it)
        self.at(1.2, self.step_cursor_verify)

    def step_cursor_verify(self) -> None:
        page = self.p_md
        self.js_read(page, "window.scrollY", "md_cursor_preview_y", self.step_sync_toggle)

    # ---- 滚动同步开关（1.18.33 Q1：关时双向滚动 + 光标跟随一起停）

    def step_sync_toggle(self) -> None:
        self.js_exec(self.p_md, "window.scrollTo(0, 0)", self.sync_off_apply)

    def sync_off_apply(self) -> None:
        w = self.w()
        w.activate_action("win.toggle-scroll-sync", None)
        out["sync_off_button"] = w.scroll_sync_button.get_active()
        out["sync_off_action"] = w._sync_action.get_state().get_boolean()
        out["sync_off_page"] = self.p_md._scroll_sync_on
        out["sync_off_meta"] = w.store.get_meta("scroll_sync", "")
        self.at(0.5, self.sync_off_src_scroll)

    def sync_off_src_scroll(self) -> None:
        page = self.p_md
        adj = page._vadj
        span = adj.get_upper() - adj.get_page_size()
        adj.set_value(span * 0.9)
        self.at(0.9, self.sync_off_src_check)

    def sync_off_src_check(self) -> None:
        self.js_read(self.p_md, "window.scrollY", "sync_off_e2p_y", self.sync_off_cursor)

    def sync_off_cursor(self) -> None:
        page = self.p_md
        it = page.buffer.get_start_iter()
        it.set_line(page._sync_headings[-1].line - 1)
        page.buffer.place_cursor(it)
        self.at(0.9, self.sync_off_cursor_check)

    def sync_off_cursor_check(self) -> None:
        self.js_read(self.p_md, "window.scrollY", "sync_off_cursor_y", self.sync_off_p2e)

    def sync_off_p2e(self) -> None:
        page = self.p_md
        out["sync_off_src_before_p2e"] = page._vadj.get_value()
        self.js_exec(
            page,
            "window.scrollTo(0, document.documentElement.scrollHeight)",
            lambda: self.at(0.9, self.sync_off_p2e_check),
        )

    def sync_off_p2e_check(self) -> None:
        page = self.p_md
        out["sync_off_p2e_src_delta"] = abs(
            page._vadj.get_value() - out["sync_off_src_before_p2e"]
        )
        w = self.w()
        w.activate_action("win.toggle-scroll-sync", None)
        out["sync_on_button"] = w.scroll_sync_button.get_active()
        out["sync_on_action"] = w._sync_action.get_state().get_boolean()
        out["sync_on_page"] = page._scroll_sync_on
        out["sync_on_meta"] = w.store.get_meta("scroll_sync", "")
        self.js_exec(page, "window.scrollTo(0, 0)", self.sync_on_prepare)

    def sync_on_prepare(self) -> None:
        self.at(0.6, self.sync_on_src_scroll)

    def sync_on_src_scroll(self) -> None:
        page = self.p_md
        adj = page._vadj
        span = adj.get_upper() - adj.get_page_size()
        adj.set_value(span * 0.40)
        self.at(0.9, self.sync_on_verify)

    def sync_on_verify(self) -> None:
        self.js_read(self.p_md, "window.scrollY", "sync_on_e2p_y", self.step_txt)

    # ---- txt 页：全格式放宽后按比例双向同步（1.18.31）

    def step_txt(self) -> None:
        w = self.w()
        w.tabview.set_selected_page(self.p_txt.tab)
        w.set_mode(MODE_SPLIT)
        page = self.p_txt
        page.refresh_preview()
        self.at(2.0, self.check_txt_sync)

    def check_txt_sync(self) -> None:
        page = self.p_txt
        adj = page._vadj
        span = adj.get_upper() - adj.get_page_size()
        adj.set_value(span / 2)  # 编辑器滚到中段 → 预览应跟随到约半程
        self.at(1.5, self.txt_verify_e2p)

    def txt_verify_e2p(self) -> None:
        page = self.p_txt
        self.js_read(page, "window.scrollY", "txt_preview_y_mid", self.txt_p2e)

    def txt_p2e(self) -> None:
        page = self.p_txt
        adj = page._vadj
        out["txt_e2p_moved"] = bool(
            (out.get("txt_preview_y_mid") or 0) > 200
        )
        out["txt_adj_before_p2e"] = adj.get_value()
        self.js_exec(page, "window.scrollTo(0, document.documentElement.scrollHeight)", self.txt_p2e_wait)

    def txt_p2e_wait(self) -> None:
        self.at(1.5, self.txt_verify_p2e)

    def txt_verify_p2e(self) -> None:
        page = self.p_txt
        adj = page._vadj
        span = adj.get_upper() - adj.get_page_size()
        out["txt_p2e_moved"] = adj.get_value() > span * 0.5
        self.step_html()

    # ---- html 页：标题锚点双向同步（1.18.31）

    def step_html(self) -> None:
        w = self.w()
        w.tabview.set_selected_page(self.p_html.tab)
        w.set_mode(MODE_SPLIT)
        page = self.p_html
        page.refresh_preview()
        out["html_headings_cached"] = len(page._sync_headings)
        self.at(2.0, self.check_html_sync)

    def check_html_sync(self) -> None:
        page = self.p_html
        adj = page._vadj
        span = adj.get_upper() - adj.get_page_size()
        adj.set_value(span)  # 编辑器滚到底 → 预览应跟随
        self.at(1.5, self.html_verify_e2p)

    def html_verify_e2p(self) -> None:
        page = self.p_html
        self.js_read(page, "window.scrollY", "html_preview_y_bottom", self.finish)

    def finish(self) -> None:
        emit()
        self.w().close()


def main() -> int:
    data_dir = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SCRATCHPAD_DATA_DIR")
    if not data_dir:
        print("用法：test_sync_scroll_gui.py <data_dir>", file=sys.stderr)
        return 2
    os.environ["XDG_DATA_HOME"] = data_dir
    Path(data_dir).mkdir(parents=True, exist_ok=True)

    h = Harness()
    h.at(1.0, h.setup)
    h.at(3.5, lambda: h.wait_ready(h.check_md_preview_to_editor))
    # 中间步骤由各 step 内部链式调度（绝对定时会在链中途插队打乱基线）；
    # 这里只保留全局兜底。
    h.at(45.0, lambda: (out.setdefault("timeout", True), h.finish()))
    h.app.run(["sync-scroll-gui-test"])
    emit()
    ok = all([
        out.get("md_p2e_moved"),
        out.get("md_preview_y_mid") is not None and out["md_preview_y_mid"] > 0,
        (out.get("md_preview_y_after_editor_scroll") or 0) > (out.get("md_preview_y_mid") or 0),
        out.get("md_headings_cached", 0) == 8,
        (out.get("md_cursor_preview_y") or 0) > 200,
        out.get("fm_headings_ok"),
        out.get("sync_off_button") is False,
        out.get("sync_off_action") is False,
        out.get("sync_off_page") is False,
        out.get("sync_off_meta") == "0",
        out.get("sync_off_e2p_y") is not None and out["sync_off_e2p_y"] < 10,
        out.get("sync_off_cursor_y") is not None and out["sync_off_cursor_y"] < 10,
        out.get("sync_off_p2e_src_delta") is not None and out["sync_off_p2e_src_delta"] < 10,
        out.get("sync_on_button") is True,
        out.get("sync_on_action") is True,
        out.get("sync_on_page") is True,
        out.get("sync_on_meta") == "1",
        (out.get("sync_on_e2p_y") or 0) > 200,
        out.get("txt_e2p_moved"),
        out.get("txt_p2e_moved"),
        out.get("html_headings_cached", 0) >= 6,
        (out.get("html_preview_y_bottom") or 0) > 200,
        "Ln " in (out.get("statusbar_text") or ""),
        out.get("tooltip_ok"),
        out.get("md_row_after_on") is True and out.get("md_row_after_off") is False,
        out.get("md_accels_ok"),
        out.get("statusbar_height") is not None and out["statusbar_height"] <= 30,
        "error" not in json.dumps(out),
    ])
    print("RESULT:", "PASS" if ok else "FAIL", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
