from __future__ import annotations

import ctypes
import sys
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication  # noqa: E402

from snaptext.services.hotkey import (  # noqa: E402
    MOD_NOREPEAT,
    HotkeyConflictError,
    HotkeyService,
    parse_hotkey,
)

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Win32 hotkey tests")

TEST_A = "ctrl+alt+shift+f9"
TEST_B = "ctrl+alt+shift+f10"
TEST_C = "ctrl+alt+shift+f8"

_USER32 = None


def _user32():
    global _USER32
    if _USER32 is not None:
        return _USER32
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL
    user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
    user32.keybd_event.restype = None
    _USER32 = user32
    return user32


def _press_hotkey(spec: str) -> None:
    mods, vk = parse_hotkey(spec)
    user32 = _user32()
    modifier_vks = []
    if mods & 0x0002:
        modifier_vks.append(0x11)  # VK_CONTROL
    if mods & 0x0001:
        modifier_vks.append(0x12)  # VK_MENU
    if mods & 0x0004:
        modifier_vks.append(0x10)  # VK_SHIFT
    if mods & 0x0008:
        modifier_vks.append(0x5B)  # VK_LWIN
    for modifier in modifier_vks:
        user32.keybd_event(modifier, 0, 0, 0)
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)
    for modifier in reversed(modifier_vks):
        user32.keybd_event(modifier, 0, 2, 0)


def _wait_until(app: QCoreApplication, predicate, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


def test_register_emits_triggered_on_global_hotkey(qt_app) -> None:
    service = HotkeyService()
    fired: list[bool] = []
    service.triggered.connect(lambda: fired.append(True))
    try:
        service.register(TEST_A)
        assert service.registered is True
        assert service.hotkey == TEST_A

        _press_hotkey(TEST_A)
        _wait_until(qt_app, lambda: fired)
        assert fired == [True]
    finally:
        service.close()

    assert service.registered is False
    assert service.hotkey is None

    fired.clear()
    _press_hotkey(TEST_A)
    _wait_until(qt_app, lambda: fired, timeout=0.25)
    assert fired == []


def test_register_replaces_previous_hotkey(qt_app) -> None:
    service = HotkeyService()
    fired: list[bool] = []
    service.triggered.connect(lambda: fired.append(True))
    try:
        service.register(TEST_A)
        service.register(TEST_B)
        assert service.hotkey == TEST_B

        _press_hotkey(TEST_A)
        _wait_until(qt_app, lambda: fired, timeout=0.25)
        assert fired == []

        _press_hotkey(TEST_B)
        _wait_until(qt_app, lambda: fired)
        assert fired == [True]
    finally:
        service.close()


def test_second_service_gets_conflict_until_first_unregisters(qt_app) -> None:
    first = HotkeyService()
    second = HotkeyService()
    try:
        first.register(TEST_A)
        with pytest.raises(HotkeyConflictError) as excinfo:
            second.register(TEST_A)
        assert "Ctrl+Alt+Shift+F9" in str(excinfo.value)
        assert second.registered is False

        first.unregister()
        assert first.registered is False
        second.register(TEST_A)
        assert second.hotkey == TEST_A
    finally:
        first.close()
        second.close()


def test_conflict_keeps_previous_registration_active(qt_app) -> None:
    service = HotkeyService()
    fired: list[bool] = []
    service.triggered.connect(lambda: fired.append(True))
    mods, vk = parse_hotkey(TEST_B)
    user32 = _user32()
    assert user32.RegisterHotKey(None, 0x6B01, mods | MOD_NOREPEAT, vk)
    try:
        service.register(TEST_A)
        with pytest.raises(HotkeyConflictError):
            service.register(TEST_B)
        assert service.registered is True
        assert service.hotkey == TEST_A

        _press_hotkey(TEST_A)
        _wait_until(qt_app, lambda: fired)
        assert fired == [True]
    finally:
        user32.UnregisterHotKey(None, 0x6B01)
        service.close()


def test_conflict_on_first_registration_leaves_unregistered() -> None:
    service = HotkeyService()
    mods, vk = parse_hotkey(TEST_B)
    user32 = _user32()
    assert user32.RegisterHotKey(None, 0x6B02, mods | MOD_NOREPEAT, vk)
    try:
        with pytest.raises(HotkeyConflictError):
            service.register(TEST_B)
        assert service.registered is False
        assert service.hotkey is None
    finally:
        user32.UnregisterHotKey(None, 0x6B02)
        service.close()


def test_invalid_spec_does_not_register() -> None:
    service = HotkeyService()
    try:
        with pytest.raises(ValueError):
            service.register("ctrl+alt+!")
        assert service.registered is False
    finally:
        service.close()


def test_close_then_register_again(qt_app) -> None:
    service = HotkeyService()
    try:
        service.register(TEST_A)
        service.close()
        assert service.registered is False

        service.register(TEST_C)
        assert service.registered is True
        assert service.hotkey == TEST_C
    finally:
        service.close()
