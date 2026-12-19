"""Global hotkey service: Win32 ``RegisterHotKey`` + ``QAbstractNativeEventFilter``.

No polling loop: Windows delivers ``WM_HOTKEY`` through Qt's native event
dispatcher, which we intercept for both ``windows_generic_MSG`` and
``windows_dispatcher_MSG``.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

from snaptext.services.hotkey_spec import (
    ERROR_HOTKEY_ALREADY_REGISTERED,
    HOTKEY_ID,
    MOD_NOREPEAT,
    WM_HOTKEY,
    HotkeyConflictError,
    HotkeyError,
    format_hotkey,
    parse_hotkey,
    register_with_prompt,
)

IS_WINDOWS = sys.platform == "win32"

_USER32 = None


def _user32():
    global _USER32
    if _USER32 is not None:
        return _USER32
    if not IS_WINDOWS:
        raise HotkeyError("Global hotkeys are only supported on Windows")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL
    _USER32 = user32
    return user32


class _HotkeyEventFilter(QAbstractNativeEventFilter):
    def __init__(self, service: HotkeyService) -> None:
        super().__init__()
        self._service = service

    def nativeEventFilter(self, event_type, message):  # type: ignore[override]
        try:
            if bytes(event_type) not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                return False
            msg = ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents
        except Exception:
            return False
        if msg.message == WM_HOTKEY and int(msg.wParam) == HOTKEY_ID:
            self._service._handle_hotkey()
            return True
        return False


class HotkeyService(QObject):
    """Registers one global hotkey and emits :attr:`triggered` when pressed."""

    triggered = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._filter: _HotkeyEventFilter | None = None
        self._app: QCoreApplication | None = None
        self._registered = False
        self._spec: str | None = None

    @property
    def registered(self) -> bool:
        return self._registered

    @property
    def hotkey(self) -> str | None:
        return self._spec if self._registered else None

    def register(self, spec: str) -> None:
        """Register ``spec``, replacing any current hotkey.

        Raises ``ValueError`` for an invalid spec, ``HotkeyError`` when Windows
        refuses registration, or ``HotkeyConflictError`` when another
        application owns the combination. On failure the previous hotkey is
        restored when possible.
        """
        mods, vk = parse_hotkey(spec)
        if not IS_WINDOWS:
            raise HotkeyError("Global hotkeys are only supported on Windows")

        self._ensure_filter()
        user32 = _user32()
        previous = self._spec if self._registered else None

        if self._registered:
            user32.UnregisterHotKey(None, HOTKEY_ID)
            self._registered = False

        if not user32.RegisterHotKey(None, HOTKEY_ID, mods | MOD_NOREPEAT, vk):
            code = ctypes.get_last_error()
            if previous is not None:
                previous_mods, previous_vk = parse_hotkey(previous)
                restored = user32.RegisterHotKey(
                    None, HOTKEY_ID, previous_mods | MOD_NOREPEAT, previous_vk
                )
                if restored:
                    self._registered = True
                    self._spec = previous
                else:
                    self._spec = None
            if code == ERROR_HOTKEY_ALREADY_REGISTERED:
                raise HotkeyConflictError(
                    f"hotkey {format_hotkey(spec)} is already registered by another application"
                )
            raise HotkeyError(f"could not register hotkey {format_hotkey(spec)} (error {code})")

        self._registered = True
        self._spec = spec

    def unregister(self) -> None:
        if self._registered and IS_WINDOWS:
            try:
                _user32().UnregisterHotKey(None, HOTKEY_ID)
            finally:
                self._registered = False
                self._spec = None
        else:
            self._registered = False
            self._spec = None

    def close(self) -> None:
        self.unregister()
        if self._filter is not None and self._app is not None:
            self._app.removeNativeEventFilter(self._filter)
        self._filter = None
        self._app = None

    def _ensure_filter(self) -> None:
        app = QCoreApplication.instance()
        if app is None:
            raise HotkeyError("a Qt application must exist before registering a hotkey")
        if self._filter is None:
            self._filter = _HotkeyEventFilter(self)
            app.installNativeEventFilter(self._filter)
            self._app = app

    def _handle_hotkey(self) -> None:
        self.triggered.emit()


__all__ = [
    "HotkeyConflictError",
    "HotkeyError",
    "HotkeyService",
    "format_hotkey",
    "parse_hotkey",
    "register_with_prompt",
]
