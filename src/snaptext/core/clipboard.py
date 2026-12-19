"""Clipboard integration.

Normal copies go through Qt. Private copies (``--private-clipboard`` equivalent)
must set Windows clipboard formats that Qt does not expose, so they are written
directly through Win32.
"""

from __future__ import annotations

import ctypes
import struct
import sys
import time
from ctypes import wintypes
from types import SimpleNamespace

IS_WINDOWS = sys.platform == "win32"

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
PRIVATE_CLIPBOARD_FORMATS = (
    "ExcludeClipboardContentFromMonitorProcessing",
    "CanIncludeInClipboardHistory",
    "CanUploadToCloudClipboard",
)

_WIN32: SimpleNamespace | None = None


class ClipboardError(RuntimeError):
    """Raised when the clipboard could not be written."""


def _unicode_payload(text: str) -> bytes:
    """UTF-16-LE bytes with the terminating NUL required by CF_UNICODETEXT."""
    return (text + "\0").encode("utf-16-le")


def _load_win32() -> SimpleNamespace:
    global _WIN32
    if _WIN32 is not None:
        return _WIN32
    if not IS_WINDOWS:
        raise ClipboardError("the Win32 clipboard is only available on Windows")

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalUnlock.restype = wintypes.BOOL

    _WIN32 = SimpleNamespace(user32=user32, kernel32=kernel32)
    return _WIN32


def _global_alloc(kernel32: object, data: bytes) -> int | None:
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        return None
    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        return None
    ctypes.memmove(pointer, data, len(data))
    kernel32.GlobalUnlock(handle)
    return handle


def copy_text_win32(text: str, private: bool = False) -> None:
    """Write text to the Windows clipboard, optionally excluding history/cloud sync."""
    api = _load_win32()
    user32, kernel32 = api.user32, api.kernel32
    payload = _unicode_payload(text)

    for _ in range(20):  # another app may hold the clipboard for a moment
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise ClipboardError("could not open the clipboard")

    try:
        user32.EmptyClipboard()
        handle = _global_alloc(kernel32, payload)
        if not handle or not user32.SetClipboardData(CF_UNICODETEXT, handle):
            raise ClipboardError("SetClipboardData failed")

        if private:
            flag = struct.pack("<I", 0)
            for name in PRIVATE_CLIPBOARD_FORMATS:
                fmt = user32.RegisterClipboardFormatW(name)
                if not fmt:
                    continue
                flag_handle = _global_alloc(kernel32, flag)
                if flag_handle:
                    user32.SetClipboardData(fmt, flag_handle)
    finally:
        user32.CloseClipboard()


def _copy_via_qt(text: str) -> None:
    try:
        from PySide6.QtGui import QGuiApplication
    except ImportError as exc:
        raise ClipboardError(f"Qt clipboard is unavailable: {exc}") from exc

    app = QGuiApplication.instance()
    if app is None:
        raise ClipboardError("no Qt application is running")
    app.clipboard().setText(text)


class ClipboardService:
    """Copies recognized text to the clipboard."""

    def copy_text(self, text: str, private: bool = False) -> None:
        if private:
            copy_text_win32(text, private=True)
            return

        try:
            _copy_via_qt(text)
        except ClipboardError:
            # Outside a Qt context (tests, headless utilities) fall back to Win32.
            if IS_WINDOWS:
                copy_text_win32(text, private=False)
            else:
                raise


__all__ = [
    "CF_UNICODETEXT",
    "PRIVATE_CLIPBOARD_FORMATS",
    "ClipboardError",
    "ClipboardService",
    "copy_text_win32",
]
