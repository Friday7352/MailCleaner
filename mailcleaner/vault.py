"""Encrypted secret storage. On Windows, encrypted with DPAPI for the current user.

Holds app passwords, the dashboard password hash, the session key, the Discord webhook,
and Outlook token caches. Elsewhere (tests, Linux) the file is only protected by permissions.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import threading
from pathlib import Path

_MAGIC_DPAPI = b"MCD1"
_MAGIC_PLAIN = b"MCP1"


def _dpapi(data: bytes, encrypt: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = BLOB()
    entropy_raw = b"Mail Cleaner secrets"
    ebuf = ctypes.create_string_buffer(entropy_raw, len(entropy_raw))
    entropy = BLOB(len(entropy_raw), ctypes.cast(ebuf, ctypes.POINTER(ctypes.c_char)))
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    args = ((ctypes.byref(blob_in), "Mail Cleaner", ctypes.byref(entropy), None, None, 0x1, ctypes.byref(blob_out))
            if encrypt else
            (ctypes.byref(blob_in), None, ctypes.byref(entropy), None, None, 0x1, ctypes.byref(blob_out)))
    if not fn(*args):
        raise OSError(f"DPAPI {'encrypt' if encrypt else 'decrypt'} failed (error {ctypes.GetLastError()})")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


class SecretStore:
    def __init__(self, path: str | Path, use_dpapi: bool | None = None):
        self.path = Path(path)
        self.use_dpapi = (sys.platform == "win32") if use_dpapi is None else use_dpapi
        self._lock = threading.Lock()

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        raw = self.path.read_bytes()
        magic, body = raw[:4], raw[4:]
        if magic == _MAGIC_DPAPI:
            body = _dpapi(body, encrypt=False)
        elif magic == _MAGIC_PLAIN:
            body = base64.b64decode(body)
        else:
            raise ValueError("Unrecognised secrets file")
        return json.loads(body.decode("utf-8"))

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = json.dumps(data).encode("utf-8")
        payload = (_MAGIC_DPAPI + _dpapi(body, encrypt=True)) if self.use_dpapi else \
            (_MAGIC_PLAIN + base64.b64encode(body))
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(payload)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    def get(self, key: str, default=None):
        with self._lock:
            return self._load().get(key, default)

    def set(self, key: str, value) -> None:
        with self._lock:
            data = self._load()
            data[key] = value
            self._save(data)

    def delete(self, key: str) -> None:
        with self._lock:
            data = self._load()
            if data.pop(key, None) is not None:
                self._save(data)

    def keys(self) -> list[str]:
        with self._lock:
            return list(self._load())


def app_password_key(mailbox: str) -> str:
    return f"mailbox:{mailbox}:app_password"


def token_cache_key(mailbox: str) -> str:
    return f"mailbox:{mailbox}:msal_cache"
