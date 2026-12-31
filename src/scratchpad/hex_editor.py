"""外挂独立式十六进制编辑器（1.18.50）。

独立进程运行，不触碰主应用的 SQLite / 文档模型，只作用于有真实路径的磁盘文件：
    /usr/bin/gscratchpad-hex <文件>        （deb 安装后）
    python3 -m scratchpad.hex_editor <文件> （源码运行）

安全默认（用户 Q3 拍板）：
- 打开即只读，需显式切到「可编辑」才能改字节；
- Ctrl+S / 保存按钮写回时先弹确认，写回前自动备份 <文件>.hexbak；
- 超过 2 MiB 的文件拒绝载入并明确提示，避免整篇渲染卡死。

交互：光标落在 HEX 区输入 0-9a-f 改半字节并自动前进；落在 ASCII 区输入可打印
字符改整字节；方向键等导航键由 TextView 原生处理；不修改文件长度（只改现有字节）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import hex_model as hm  # noqa: E402


class HexEditorWindow(Adw.ApplicationWindow):
    def __init__(self, application: Adw.Application, path: Path) -> None:
        super().__init__(application=application, default_width=920, default_height=680)
        self.path = path
        self.data = bytearray()
        self.editable = False
        self.modified = False
        self._sel_dialog = None
        try:
            raw = path.read_bytes()
        except OSError as exc:
            self._fatal(f"无法读取文件：{exc}")
            return
        if len(raw) > hm.MAX_BYTES:
            self._fatal(
                f"文件 {len(raw) / 1024 / 1024:.1f} MiB 超过 2 MiB 上限，"
                "为避免卡顿请用专用 HEX 工具打开。"
            )
            return
        self.data = bytearray(raw)
        self.set_title(f"十六进制编辑 · {path.name}")
        self._build_ui()
        self._render_all()
        self._update_status()

    def _fatal(self, message: str) -> None:
        dlg = Adw.AlertDialog(heading="无法打开", body=message)
        dlg.add_response("ok", "关闭")
        dlg.connect("response", lambda *_a: self.close())
        dlg.present(self)

    def _build_ui(self) -> None:
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        title = Adw.WindowTitle(title="十六进制编辑", subtitle=str(self.path))
        header.set_title_widget(title)

        self._edit_switch = Gtk.Switch(tooltip_text="开启后可修改字节（默认只读）")
        self._edit_switch.connect("notify::active", self._on_edit_switch)
        header.pack_end(self._edit_switch)
        header.pack_end(Gtk.Label(label="可编辑", css_classes=["dim-label"]))

        save_btn = Gtk.Button(label="写回…", css_classes=["suggested-action"],
                              sensitive=False)
        save_btn.connect("clicked", lambda *_: self._confirm_write())
        self._save_btn = save_btn
        header.pack_start(save_btn)
        toolbar.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.view = Gtk.TextView(editable=False, monospace=True, cursor_visible=True)
        self.view.set_wrap_mode(Gtk.WrapMode.NONE)
        self.view.set_left_margin(12)
        self.view.set_top_margin(10)
        self.view.set_css_classes(["hex-editor"])
        self._buf = self.view.get_buffer()
        key = Gtk.EventControllerKey()
        key.connect("key-pressed", self._on_key)
        self.view.add_controller(key)
        scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        scroller.set_child(self.view)
        body.append(scroller)

        self._status = Gtk.Label(label="", xalign=0, margin_start=12,
                                 margin_end=12, margin_top=4, margin_bottom=4,
                                 css_classes=["dim-label"])
        body.append(self._status)
        toolbar.set_content(body)
        self.set_content(toolbar)

    def _render_all(self) -> None:
        self._buf.set_text("\n".join(hm.format_rows(self.data)))

    def _line_iter(self, row: int):
        """GTK 4.22 经 Python 暴露 get_iter_at_line 为 (ok, iter) 元组。"""
        ok, it = self._buf.get_iter_at_line(row)
        return it if ok else None

    def _render_row(self, row: int) -> None:
        lines = hm.format_rows(self.data)
        if row < 0 or row >= len(lines):
            return
        _start, end = self._buf.get_bounds()
        it = self._line_iter(row)
        if it is None:
            return
        line_end = (
            self._line_iter(row + 1)
            if row + 1 < self._buf.get_line_count() else end
        )
        if line_end is None:
            return
        self._buf.delete(it, line_end)
        insert_at = self._line_iter(row)
        self._buf.insert(insert_at, lines[row] + ("\n" if row + 1 < len(lines) else ""))

    def _cursor_cell(self) -> tuple[int, int] | None:
        """当前光标 (row, col)；无光标返回 None。"""
        mark = self._buf.get_insert()
        it = self._buf.get_iter_at_mark(mark)
        return it.get_line(), it.get_line_offset()

    def _place_cell(self, row: int, col: int) -> None:
        n = self._buf.get_line_count()
        row = max(0, min(row, n - 1))
        it = self._line_iter(row)
        if it is None:
            return
        col = max(0, min(col, hm.LINE_WIDTH - 1))
        if not it.forward_chars(col):
            it = self._line_iter(row)
            it.set_line_offset(min(col, it.get_chars_in_line()))
        self._buf.place_cursor(it)
        self.view.scroll_to_mark(self._buf.get_insert(), 0.1, True, 0.0, 0.3)

    def _on_edit_switch(self, sw, *_ps) -> None:
        self.editable = bool(sw.get_active())
        self._update_status()

    def _on_key(self, _ctrl, keyval: int, _code: int, state) -> bool:
        if (state & Gdk.ModifierType.CONTROL_MASK) and keyval == Gdk.KEY_s:
            if self.modified:
                self._confirm_write()
            return True
        if (state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK)):
            return False
        cell = self._cursor_cell()
        if cell is None:
            return False
        row, col = cell
        target = hm.cell_to_byte(row, col, len(self.data))
        if target is None:
            return False
        byte_index, half = target
        cp = Gdk.keyval_to_unicode(keyval)
        if cp == 0:
            return False
        ch = chr(cp)
        if not self.editable:
            return True  # 只读态吞掉输入，不插入也不移动
        if half == "ascii":
            if not hm.set_ascii(self.data, byte_index, ch):
                return True
            nxt = hm.byte_to_cell(byte_index, "ascii")
            advance = 1
        else:
            if not hm.set_nibble(self.data, byte_index, half, ch):
                return True
            if half == "hex-hi":
                nxt = hm.byte_to_cell(byte_index, "hex-lo")
            else:
                nb = byte_index + 1
                if nb < len(self.data):
                    nxt = hm.byte_to_cell(nb, "hex-hi")
                else:
                    nxt = hm.byte_to_cell(byte_index, "hex-lo")
            advance = 1
        self.modified = True
        self._save_btn.set_sensitive(True)
        self._render_row(row)
        if advance:
            self._place_cell(nxt[0], nxt[1])
        self._update_status(byte_index)
        return True

    def _update_status(self, byte_index: int = 0) -> None:
        mode = "可编辑" if self.editable else "只读"
        flag = " · 未写回" if self.modified else ""
        self._status.set_text(
            f"{mode}{flag} · {len(self.data)} 字节 · 当前偏移 0x{byte_index:08X}"
        )

    def _confirm_write(self) -> None:
        dlg = Adw.AlertDialog(
            heading="写回文件？",
            body=f"将把修改写入「{self.path.name}」，写回前自动保存 .hexbak 备份。",
        )
        dlg.add_response("cancel", "取消")
        dlg.add_response("write", "写回")
        dlg.set_default_response("cancel")
        dlg.set_response_appearance("write", Adw.ResponseAppearance.SUGGESTED)
        dlg.connect("response", self._on_write_response)
        self._sel_dialog = dlg
        dlg.present(self)

    def _on_write_response(self, _dlg, response: str) -> None:
        self._sel_dialog = None
        if response != "write":
            return
        try:
            bak = hm.write_back(self.path, self.data, backup=True)
        except OSError as exc:
            err = Adw.AlertDialog(heading="写回失败", body=str(exc))
            err.add_response("ok", "确定")
            err.present(self)
            return
        self.modified = False
        self._save_btn.set_sensitive(False)
        self._update_status()
        msg = f"已写回「{self.path.name}」，备份：{bak.name}" if bak else f"已写回「{self.path.name}」"
        self._status.set_text(msg)


class HexEditorApp(Adw.Application):
    def __init__(self, path: Path) -> None:
        super().__init__(application_id="io.github.gscratchpad.HexEditor",
                         flags=Gio.ApplicationFlags.NON_UNIQUE)
        self._path = path

    def do_activate(self) -> None:
        win = HexEditorWindow(self, self._path)
        self.add_window(win)
        win.present()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if len(argv) < 2:
        print("用法：gscratchpad-hex <文件路径>", file=sys.stderr)
        return 2
    path = Path(argv[1]).expanduser()
    if not path.is_file():
        print(f"不是文件：{path}", file=sys.stderr)
        return 2
    app = HexEditorApp(path)
    return app.run([argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
