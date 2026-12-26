# -*- coding: utf-8 -*-
"""WebDAV 口令加密存储（对齐 zibsolk / Android SecretBox 的 iv:body 格式）。

本地 AES-256-GCM 密钥文件权限 0600，位于数据目录 `.secret.key`。
密文格式沿用 `base64(iv):base64(ciphertext)`。
"""
from __future__ import annotations

import base64
import os
from pathlib import Path

from . import paths

SCHEME = "AES-256-GCM"


def _key_path() -> Path:
    return paths.data_root() / ".secret.key"


def _get_key(create: bool = True) -> bytes | None:
    p = _key_path()
    if p.exists():
        return p.read_bytes()
    if not create:
        return None
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    p.parent.mkdir(parents=True, exist_ok=True)
    key = AESGCM.generate_key(bit_length=256)
    fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key)
    return key


def encrypt(plain: str) -> str:
    if not plain:
        return ""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = _get_key(True)
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, plain.encode("utf-8"), None)
    return base64.b64encode(nonce).decode() + ":" + base64.b64encode(ct).decode()


def decrypt(stored: str | None) -> str:
    if not stored or ":" not in stored:
        return ""
    key = _get_key(False)
    if key is None:
        return ""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    try:
        iv_b64, body_b64 = stored.split(":", 1)
        nonce = base64.b64decode(iv_b64)
        ct = base64.b64decode(body_b64)
        return AESGCM(key).decrypt(nonce, ct, None).decode("utf-8")
    except Exception:
        return ""
