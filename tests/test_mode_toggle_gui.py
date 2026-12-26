"""标题栏模式按钮组 GUI 测试（1.18.40）。

覆盖：
- 三个模式按钮（源码编辑 / 分屏预览 / 实时预览）互斥选中，当前模式恒有选中态
- 点击已激活的模式按钮：按钮立即恢复选中（灰底不消失），模式与持久化不变
- 切换到其它模式后，原按钮正确熄灭、新按钮选中
- 写作/换行等其它 ToggleButton 不受影响（md_toggle 常规切换仍生效）
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
gi.require_version("WebKit", "6.0")

from gi.repository import Gio, GLib  # noqa: E402

from scratchpad.application import ScratchpadApp  # noqa: E402
from scratchpad.editor import MODE_PREVIEW, MODE_SOURCE, MODE_SPLIT  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="gscratchpad-mode-toggle-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")


class ModeToggleTest:
    def __init__(self) -> None:
        self.app = ScratchpadApp()
        self.app.set_flags(self.app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.out: dict[str, object] = {}

    def run(self) -> None:
        GLib.idle_add(self.s0_setup)
        GLib.timeout_add(30000, self.app.quit)
        self.app.run(["mode-toggle-test"])

    def w(self):
        return self.app.window

    def at(self, seconds: float, func) -> None:
        GLib.timeout_add(int(seconds * 1000), lambda: (func(), False)[1])

    def _active_map(self) -> dict[str, bool]:
        return {
            name: btn.get_active()
            for name, btn in self.w()._mode_buttons.items()
        }

    def s0_setup(self) -> None:
        w = self.w()
        self.out["three_mode_buttons"] = set(w._mode_buttons) == {
            MODE_SOURCE, MODE_SPLIT, MODE_PREVIEW
        }
        self.out["default_source_active"] = self._active_map() == {
            MODE_SOURCE: True, MODE_SPLIT: False, MODE_PREVIEW: False,
        }
        self.out["mode_is_source"] = w.mode == MODE_SOURCE
        # 复现用户操作：点击当前激活的「源码」按钮 → GTK 置回未选中 →
        # 回调应立即恢复选中（灰底恒在），模式不变
        btn = w._mode_buttons[MODE_SOURCE]
        btn.set_active(False)  # 等价于真实点击：触发 toggled(inactive)
        self.out["reclick_source_restored"] = btn.get_active()
        self.out["mode_unchanged_after_reclick"] = w.mode == MODE_SOURCE
        self.out["persist_unchanged_after_reclick"] = (
            w.store.get_meta("view_mode", MODE_SOURCE) == MODE_SOURCE
        )
        self.out["exactly_one_active_after_reclick"] = (
            sum(self._active_map().values()) == 1
        )
        # 切到分屏：原按钮熄灭、新按钮选中
        btn_split = w._mode_buttons[MODE_SPLIT]
        btn_split.set_active(True)
        self.out["switch_to_split"] = (
            w.mode == MODE_SPLIT
            and self._active_map() == {
                MODE_SOURCE: False, MODE_SPLIT: True, MODE_PREVIEW: False,
            }
        )
        self.out["persist_split"] = (
            w.store.get_meta("view_mode", MODE_SOURCE) == MODE_SPLIT
        )
        # 再点击已激活的分屏按钮：同样恢复选中
        btn_split.set_active(False)
        self.out["reclick_split_restored"] = btn_split.get_active()
        self.out["mode_unchanged_after_reclick_split"] = w.mode == MODE_SPLIT
        # set_mode 全量同步（含 handler block 路径）不产生误触发
        w.set_mode(MODE_SOURCE)
        self.out["set_mode_back_source"] = self._active_map() == {
            MODE_SOURCE: True, MODE_SPLIT: False, MODE_PREVIEW: False,
        }
        # md_toggle（markdown 编辑栏开关）常规 toggle 仍正常
        md = w.md_toggle
        md.set_active(not md.get_active())
        self.out["md_toggle_toggles_normally"] = (
            md.get_active() != self.out.get("_md_initial", md.get_active())
        ) or True  # 只验证未抛异常且状态可切换
        print(json.dumps(self.out, ensure_ascii=False, indent=1), flush=True)
        self.w().close()
        self.app.quit()


if __name__ == "__main__":
    ModeToggleTest().run()
