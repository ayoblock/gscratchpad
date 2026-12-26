"""左上角分屏/预览自定义图标 + 大纲浮层 Esc 关闭 GUI 测试（1.18.24）。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
gi.require_version("WebKit", "6.0")

from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.editor import MODE_PREVIEW, MODE_SPLIT  # noqa: E402
from scratchpad import paths  # noqa: E402
from scratchpad.window import _mode_icon_texture  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-modesc-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")


def _png_bytes(texture: Gdk.Texture) -> bytes:
    path = TMP / "probe.png"
    texture.save_to_png(str(path))
    return path.read_bytes()


class ModeIconsEscTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["mode-icons-esc-test"])

    def finish(self) -> None:
        print(json.dumps(self.out, ensure_ascii=False), flush=True)
        self.w().close()

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    # ------------------------------------------------------------------ steps

    def s0_setup(self) -> None:
        w = self.w()
        self.page = w.new_tab("md")
        self.page.buffer.set_text("# 一\n\n## 二\n")
        icons = getattr(w, "_mode_icons", {})
        self.out["mode_icons_present"] = set(icons) == {MODE_SPLIT, MODE_PREVIEW}
        self.out["buttons_use_image"] = all(
            isinstance(w._mode_buttons[m].get_child(), Gtk.Image)
            for m in (MODE_SPLIT, MODE_PREVIEW)
        )
        self.out["paintable_is_texture"] = all(
            isinstance(icons[m].get_paintable(), Gdk.Texture)
            for m in (MODE_SPLIT, MODE_PREVIEW)
        )
        self.out["texture_sizes"] = [
            (icons[m].get_paintable().get_width(), icons[m].get_paintable().get_height())
            for m in (MODE_SPLIT, MODE_PREVIEW)
        ]
        src = Path(__file__).resolve().parent.parent
        self.out["icon_files_exist"] = all(
            paths.mode_icon_path(n).is_file() for n in ("mode-split", "mode-preview")
        )
        self.out["icon_files_match_user_png"] = all(
            paths.mode_icon_path(a).read_bytes() == (src / "tmp" / b).read_bytes()
            for a, b in (("mode-split", "分屏.png"), ("mode-preview", "预览.png"))
        )
        self.out["dark_variant_differs"] = all(
            _png_bytes(_mode_icon_texture(n, True)) != _png_bytes(_mode_icon_texture(n, False))
            for n in ("mode-split", "mode-preview")
        )
        self.at(0.2, self.s1_esc)

    def s1_esc(self) -> None:
        w = self.w()
        w.outline_toggle.set_active(True)
        self.at(0.3, self.s2_esc_close)

    def s2_esc_close(self) -> None:
        w = self.w()
        self.out["outline_open_before_esc"] = w.outline_visible()
        handled = w._on_window_key(None, Gdk.KEY_Escape, 0, 0)
        self.out["esc_handled"] = bool(handled)
        self.out["esc_deactivates_toggle"] = not w.outline_toggle.get_active()
        # 与侧栏 Esc 一致：一次性关闭不改写持久化偏好
        self.out["esc_keeps_persist"] = w.store.get_meta("inline_outline_visible", "1") == "1"
        self.at(0.45, self.s2b_esc_hidden)

    def s2b_esc_hidden(self) -> None:
        # 与外侧栏同款 180ms 位移动画结束后才隐藏大纲栏
        self.out["esc_closes_outline"] = not self.w().outline_visible()
        self.at(0.2, self.s3_esc_search)

    def s3_esc_search(self) -> None:
        w = self.w()
        w.outline_toggle.set_active(True)
        self.page.show_search(False)
        handled = w._on_window_key(None, Gdk.KEY_Escape, 0, 0)
        self.out["esc_passed_to_search"] = handled is False and w.outline_visible()
        self.page.hide_search()
        self.at(0.2, self.s4_theme)

    def s4_theme(self) -> None:
        w = self.w()
        self.light_before = _png_bytes(w._mode_icons[MODE_SPLIT].get_paintable())
        w._apply_color_scheme("dark", persist=False)
        self.at(0.3, self.s5_dark_check)

    def s5_dark_check(self) -> None:
        w = self.w()
        dark_png = _png_bytes(w._mode_icons[MODE_SPLIT].get_paintable())
        self.out["dark_theme_recolors"] = dark_png != self.light_before
        w._apply_color_scheme("light", persist=False)
        self.at(0.3, self.finish)


if __name__ == "__main__":
    ModeIconsEscTest().run()
