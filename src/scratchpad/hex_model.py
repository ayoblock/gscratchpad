"""十六进制编辑的纯字节模型与行列映射（不依赖 GTK，便于单测）。

行格式（等宽，固定列号便于光标映射）：
    "00000000  48 65 6C 6C 6F 20 57 6F 72 6C 64 21 0A ...  |Hello World!...|"
    ├─ 0..8  偏移（8 位十六进制）
    ├─ 10..58 HEX 区：16 字节，每字节 3 列（2 位十六进制 + 1 空格）
    └─ 60..76 ASCII 区：16 字符
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

BYTES_PER_ROW = 16
OFFSET_WIDTH = 8
GAP1 = 2
HEX_START = OFFSET_WIDTH + GAP1          # 10
HEX_WIDTH = BYTES_PER_ROW * 3            # 48
ASCII_START = HEX_START + HEX_WIDTH + 2  # 60
LINE_WIDTH = ASCII_START + BYTES_PER_ROW + 1  # 77（末尾 |）
MAX_BYTES = 2 * 1024 * 1024              # 2 MiB：超过则拒绝，避免 TextView 卡顿

HEX_DIGITS = set("0123456789abcdefABCDEF")


def format_row(data: bytes | bytearray, row: int) -> str:
    """生成第 row 行的等宽文本（不足 16 字节处留空格，ASCII 区同步）。"""
    offset = row * BYTES_PER_ROW
    chunk = data[offset : offset + BYTES_PER_ROW]
    hex_part = "".join(f"{b:02X} " for b in chunk).ljust(HEX_WIDTH)
    ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
    return f"{offset:08X}  {hex_part}  |{ascii_part}|"


def format_rows(data: bytes | bytearray) -> list[str]:
    n = (len(data) + BYTES_PER_ROW - 1) // BYTES_PER_ROW
    return [format_row(data, r) for r in range(max(n, 1))]


def cell_to_byte(row: int, col: int, byte_len: int) -> tuple[int, str] | None:
    """把光标 (行, 列) 映射为 (字节索引, 'hex-hi'/'hex-lo'/'ascii')；不可编辑区返回 None。

    点击 HEX 区每个字节的第 3 列（分隔空格）归入该字节低半字节；
    点击超出实际字节数的槽位返回 None（不允许凭空扩写末行之后）。
    """
    if row < 0 or col < 0:
        return None
    base = row * BYTES_PER_ROW
    if HEX_START <= col < HEX_START + HEX_WIDTH:
        rel = col - HEX_START
        idx_in_row, slot = divmod(rel, 3)
        if idx_in_row >= BYTES_PER_ROW or base + idx_in_row >= byte_len:
            return None
        return base + idx_in_row, "hex-lo" if slot >= 1 else "hex-hi"
    if ASCII_START <= col < ASCII_START + BYTES_PER_ROW:
        idx_in_row = col - ASCII_START
        if base + idx_in_row >= byte_len:
            return None
        return base + idx_in_row, "ascii"
    return None


def byte_to_cell(byte_index: int, half: str = "hex-hi") -> tuple[int, int]:
    """反向映射：字节索引 + 半字节 → (row, col)，用于编辑后定位光标。"""
    row, idx_in_row = divmod(byte_index, BYTES_PER_ROW)
    if half == "ascii":
        return row, ASCII_START + idx_in_row
    col = HEX_START + idx_in_row * 3 + (1 if half == "hex-lo" else 0)
    return row, col


def set_nibble(data: bytearray, byte_index: int, half: str, digit: str) -> bool:
    """修改某字节的高 / 低半字节；digit 非单个十六进制字符返回 False。"""
    if len(digit) != 1 or digit not in HEX_DIGITS:
        return False
    if byte_index < 0 or byte_index >= len(data):
        return False
    val = int(digit, 16)
    if half == "ascii":
        return False
    if half == "hex-lo":
        data[byte_index] = (data[byte_index] & 0xF0) | val
    else:
        data[byte_index] = (data[byte_index] & 0x0F) | (val << 4)
    return True


def set_ascii(data: bytearray, byte_index: int, char: str) -> bool:
    """修改某字节的 ASCII 值（可打印区间 0x20..0x7E）。"""
    if len(char) != 1 or not (32 <= ord(char) < 127):
        return False
    if byte_index < 0 or byte_index >= len(data):
        return False
    data[byte_index] = ord(char)
    return True


def write_back(path: Path, data: bytes | bytearray, *, backup: bool = True) -> Path | None:
    """原子写回文件；backup=True 时先把原文件复制为 <name>.hexbak，返回备份路径。"""
    path = Path(path)
    bak: Path | None = None
    if backup and path.exists():
        bak = path.with_name(path.name + ".hexbak")
        shutil.copy2(path, bak)
    tmp = path.with_name(path.name + ".hex.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return bak
