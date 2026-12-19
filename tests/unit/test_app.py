from __future__ import annotations

import ctypes
import sys
from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QSystemTrayIcon  # noqa: E402

from snaptext.app import AppController  # noqa: E402
from snaptext.config import Settings, load_settings, save_settings  # noqa: E402
from snaptext.services.hotkey import HotkeyService  # noqa: E402
from snaptext.services.hotkey_spec import MOD_NOREPEAT, parse_hotkey  # noqa: E402
from snaptext.services.pipeline import ExtractionResult, ExtractionTimings  # noqa: E402
from snaptext.services.settings import SettingsService  # noqa: E402
from snaptext.ui.tray import TrayIcon  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Win32 hotkey wiring tests")

TEST_A = "ctrl+alt+shift+f7"
TEST_B = "ctrl+alt+shift+f6"
TEST_C = "ctrl+alt+shift+f5"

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
    _USER32 = user32
    return user32


def _block_hotkey(spec: str, hotkey_id: int) -> None:
    mods, vk = parse_hotkey(spec)
    assert _user32().RegisterHotKey(None, hotkey_id, mods | MOD_NOREPEAT, vk)


def _unblock_hotkey(hotkey_id: int) -> None:
    _user32().UnregisterHotKey(None, hotkey_id)


class FakeStartup:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[bool] = []

    def reconcile(self, enabled: bool) -> bool:
        self.calls.append(enabled)
        if self.fail:
            raise RuntimeError("registry denied")
        return False


class FakeTray(TrayIcon):
    def __init__(self, app) -> None:
        super().__init__(app, open_available=True, settings_available=True)
        self.messages: list[tuple] = []

    def showMessage(self, *args) -> None:  # type: ignore[override]
        self.messages.append(args)


class FakeCaptureFlow(QObject):
    error = Signal(str)
    selection_made = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.starts: list[float | None] = []
        self.cancel_calls = 0

    def start(self, hotkey_at: float | None = None) -> bool:
        self.starts.append(hotkey_at)
        return True

    def cancel(self) -> None:
        self.cancel_calls += 1


class FakePipeline(QObject):
    busy_changed = Signal(bool)
    succeeded = Signal(object)
    empty = Signal(object)
    failed = Signal(str)

    def __init__(self, *, accept: bool = True) -> None:
        super().__init__()
        self.accept = accept
        self.submissions: list[tuple[object, Settings]] = []
        self.close_calls = 0

    def submit(self, selection: object, settings: Settings) -> bool:
        self.submissions.append((selection, settings))
        return self.accept

    def close(self) -> None:
        self.close_calls += 1


def _make_controller(
    qt_app,
    tmp_path: Path,
    settings: Settings | None = None,
    *,
    prompt=None,
    startup: FakeStartup | None = None,
    capture_flow: FakeCaptureFlow | None = None,
    pipeline: FakePipeline | None = None,
    clock=None,
):
    path = tmp_path / "settings.json"
    if settings is not None:
        save_settings(settings, path)
    tray = FakeTray(qt_app)
    service = SettingsService(path)
    hotkey = HotkeyService()
    kwargs = {}
    if clock is not None:
        kwargs["clock"] = clock
    controller = AppController(
        qt_app,
        tray,
        service,
        hotkey,
        prompt_hotkey=prompt,
        startup_module=startup or FakeStartup(),
        capture_flow=capture_flow,
        pipeline=pipeline,
        **kwargs,
    )
    return controller, tray, service, hotkey, path


def test_start_registers_hotkey_and_reconciles_startup(qt_app, tmp_path: Path) -> None:
    startup = FakeStartup()
    settings = Settings(hotkey=TEST_A, launch_at_startup=True, notifications=False)
    controller, tray, service, hotkey, _ = _make_controller(
        qt_app, tmp_path, settings, startup=startup
    )
    try:
        controller.start()
        assert hotkey.registered is True
        assert hotkey.hotkey == TEST_A
        assert startup.calls == [True]
        assert controller.settings == settings
        assert controller.startup_error is None
    finally:
        controller.shutdown()
        controller.shutdown()

    assert hotkey.registered is False


def test_apply_settings_re_registers_hotkey_without_restart(qt_app, tmp_path: Path) -> None:
    startup = FakeStartup()
    settings = Settings(hotkey=TEST_A, launch_at_startup=True, notifications=False)
    controller, tray, service, hotkey, path = _make_controller(
        qt_app, tmp_path, settings, startup=startup
    )
    try:
        controller.start()
        updated = replace(controller.settings, hotkey=TEST_B, launch_at_startup=False, theme="dark")
        effective = controller.apply_settings(updated)

        assert effective.hotkey == TEST_B
        assert effective.theme == "dark"
        assert hotkey.registered is True
        assert hotkey.hotkey == TEST_B
        assert startup.calls == [True, False]
        assert load_settings(path) == effective

        # The previous combination was released by the re-registration.
        mods, vk = parse_hotkey(TEST_A)
        assert _user32().RegisterHotKey(None, 0x6B21, mods | MOD_NOREPEAT, vk)
        _unblock_hotkey(0x6B21)
    finally:
        controller.shutdown()


def test_start_conflict_prompts_and_persists_replacement(qt_app, tmp_path: Path) -> None:
    prompts: list[str] = []

    def prompt(message: str) -> str:
        prompts.append(message)
        return TEST_C

    settings = Settings(hotkey=TEST_B, notifications=False)
    controller, tray, service, hotkey, path = _make_controller(
        qt_app, tmp_path, settings, prompt=prompt
    )
    _block_hotkey(TEST_B, 0x6B22)
    try:
        controller.start()
        assert hotkey.registered is True
        assert hotkey.hotkey == TEST_C
        assert len(prompts) == 1
        assert "Ctrl+Alt+Shift+F6" in prompts[0]
        assert "already in use" in prompts[0]
        assert load_settings(path).hotkey == TEST_C
    finally:
        _unblock_hotkey(0x6B22)
        controller.shutdown()


def test_conflicting_settings_change_resolved_by_prompt(qt_app, tmp_path: Path) -> None:
    prompts: list[str] = []

    def prompt(message: str) -> str:
        prompts.append(message)
        return TEST_C

    settings = Settings(hotkey=TEST_A, notifications=False)
    controller, tray, service, hotkey, path = _make_controller(
        qt_app, tmp_path, settings, prompt=prompt
    )
    _block_hotkey(TEST_B, 0x6B23)
    try:
        controller.start()
        effective = controller.apply_settings(replace(controller.settings, hotkey=TEST_B))

        assert effective.hotkey == TEST_C
        assert hotkey.hotkey == TEST_C
        assert load_settings(path).hotkey == TEST_C
        assert len(prompts) == 1
        assert "Ctrl+Alt+Shift+F6" in prompts[0]
    finally:
        _unblock_hotkey(0x6B23)
        controller.shutdown()


def test_cancelled_conflicting_change_keeps_previous_hotkey(qt_app, tmp_path: Path) -> None:
    prompts: list[str] = []

    def prompt(message: str) -> str | None:
        prompts.append(message)
        return None

    settings = Settings(hotkey=TEST_A, notifications=False)
    controller, tray, service, hotkey, path = _make_controller(
        qt_app, tmp_path, settings, prompt=prompt
    )
    _block_hotkey(TEST_B, 0x6B24)
    try:
        controller.start()
        effective = controller.apply_settings(replace(controller.settings, hotkey=TEST_B))

        assert effective.hotkey == TEST_A
        assert hotkey.registered is True
        assert hotkey.hotkey == TEST_A
        assert load_settings(path).hotkey == TEST_A
        assert len(prompts) == 1
    finally:
        _unblock_hotkey(0x6B24)
        controller.shutdown()


def test_startup_reconcile_failure_is_reported_without_crash(qt_app, tmp_path: Path) -> None:
    startup = FakeStartup(fail=True)
    settings = Settings(hotkey=TEST_A, launch_at_startup=True, notifications=True)
    controller, tray, service, hotkey, path = _make_controller(
        qt_app, tmp_path, settings, startup=startup
    )
    try:
        controller.start()
        assert controller.startup_error == "registry denied"
        assert hotkey.registered is True
        assert hotkey.hotkey == TEST_A
        assert any("launch-at-startup" in message[1] for message in tray.messages)
    finally:
        controller.shutdown()


def test_tray_and_hotkey_signals_forward_to_controller(qt_app, tmp_path: Path) -> None:
    settings = Settings(hotkey=TEST_A, notifications=False)
    controller, tray, service, hotkey, path = _make_controller(qt_app, tmp_path, settings)
    events: list[str] = []
    controller.capture_requested.connect(lambda: events.append("capture"))
    controller.open_requested.connect(lambda: events.append("open"))
    controller.settings_requested.connect(lambda: events.append("settings"))
    controller.hotkey_triggered.connect(lambda: events.append("hotkey"))
    try:
        controller.start()
        tray.capture_action.trigger()
        tray.open_action.trigger()
        tray.settings_action.trigger()
        hotkey.triggered.emit()
        assert events == ["capture", "open", "settings", "hotkey"]
    finally:
        controller.shutdown()


def test_capture_flow_receives_hotkey_timestamp_and_tray_capture(qt_app, tmp_path: Path) -> None:
    flow = FakeCaptureFlow()
    settings = Settings(hotkey=TEST_A, notifications=True)
    controller, tray, service, hotkey, path = _make_controller(
        qt_app, tmp_path, settings, capture_flow=flow, clock=lambda: 42.5
    )
    try:
        controller.start()
        assert controller.capture_flow is flow
        hotkey.triggered.emit()
        assert flow.starts == [42.5]

        tray.capture_action.trigger()
        assert flow.starts == [42.5, None]

        flow.error.emit("Could not capture the screen: locked")
        assert any("Could not capture" in message[1] for message in tray.messages)
    finally:
        controller.shutdown()
        controller.shutdown()
    assert flow.cancel_calls == 1


def test_shutdown_unregisters_hotkey(qt_app, tmp_path: Path) -> None:
    settings = Settings(hotkey=TEST_A, notifications=False)
    controller, tray, service, hotkey, path = _make_controller(qt_app, tmp_path, settings)
    controller.start()
    controller.shutdown()
    controller.shutdown()
    assert hotkey.registered is False

    mods, vk = parse_hotkey(TEST_A)
    assert _user32().RegisterHotKey(None, 0x6B25, mods | MOD_NOREPEAT, vk)
    _unblock_hotkey(0x6B25)


def test_selection_is_submitted_to_pipeline_with_current_settings(qt_app, tmp_path: Path) -> None:
    flow = FakeCaptureFlow()
    pipeline = FakePipeline()
    settings = Settings(hotkey=TEST_A, notifications=False)
    controller, tray, service, hotkey, path = _make_controller(
        qt_app, tmp_path, settings, capture_flow=flow, pipeline=pipeline
    )
    selection = object()
    try:
        controller.start()
        assert controller.pipeline is pipeline
        flow.selection_made.emit(selection)
        assert pipeline.submissions == [(selection, controller.settings)]
        controller.apply_settings(replace(controller.settings, private_clipboard=True))
        flow.selection_made.emit(selection)
        assert pipeline.submissions[1][1].private_clipboard is True
    finally:
        controller.shutdown()
        controller.shutdown()
    assert pipeline.close_calls == 1
    assert flow.cancel_calls == 1


def test_pipeline_busy_state_toggles_tray_capture(qt_app, tmp_path: Path) -> None:
    flow = FakeCaptureFlow()
    pipeline = FakePipeline()
    settings = Settings(hotkey=TEST_A, notifications=False)
    controller, tray, service, hotkey, path = _make_controller(
        qt_app, tmp_path, settings, capture_flow=flow, pipeline=pipeline
    )
    try:
        controller.start()
        assert tray.busy is False
        assert tray.capture_action.isEnabled() is True

        pipeline.busy_changed.emit(True)
        assert tray.busy is True
        assert tray.capture_action.isEnabled() is False

        pipeline.busy_changed.emit(False)
        assert tray.busy is False
        assert tray.capture_action.isEnabled() is True
    finally:
        controller.shutdown()


def test_pipeline_notifications_for_success_empty_and_failure(qt_app, tmp_path: Path) -> None:
    flow = FakeCaptureFlow()
    pipeline = FakePipeline()
    settings = Settings(hotkey=TEST_A, notifications=True)
    controller, tray, service, hotkey, path = _make_controller(
        qt_app, tmp_path, settings, capture_flow=flow, pipeline=pipeline
    )
    try:
        controller.start()

        pipeline.succeeded.emit(ExtractionResult(text="hello", timings=ExtractionTimings()))
        assert tray.messages[-1][1] == "Copied 5 characters to the clipboard."
        assert tray.messages[-1][2] == QSystemTrayIcon.MessageIcon.Information

        pipeline.succeeded.emit(ExtractionResult(text="x", timings=ExtractionTimings()))
        assert tray.messages[-1][1] == "Copied 1 character to the clipboard."

        pipeline.empty.emit(ExtractionResult(text="", timings=ExtractionTimings()))
        assert "No text recognized" in tray.messages[-1][1]
        assert "clipboard unchanged" in tray.messages[-1][1]
        assert tray.messages[-1][2] == QSystemTrayIcon.MessageIcon.Warning

        pipeline.failed.emit("Windows OCR is unavailable for language 'fr-FR'")
        assert tray.messages[-1][1] == "Windows OCR is unavailable for language 'fr-FR'"
        assert tray.messages[-1][2] == QSystemTrayIcon.MessageIcon.Warning
    finally:
        controller.shutdown()


def test_pipeline_notifications_respect_settings_disabled(qt_app, tmp_path: Path) -> None:
    flow = FakeCaptureFlow()
    pipeline = FakePipeline()
    settings = Settings(hotkey=TEST_A, notifications=False)
    controller, tray, service, hotkey, path = _make_controller(
        qt_app, tmp_path, settings, capture_flow=flow, pipeline=pipeline
    )
    selection = object()
    try:
        controller.start()
        pipeline.succeeded.emit(ExtractionResult(text="hello", timings=ExtractionTimings()))
        pipeline.empty.emit(ExtractionResult(text="", timings=ExtractionTimings()))
        pipeline.failed.emit("boom")
        flow.error.emit("capture failed")
        flow.selection_made.emit(selection)
        assert tray.messages == []
        assert len(pipeline.submissions) == 1
    finally:
        controller.shutdown()


def test_selection_rejected_by_pipeline_does_not_notify(qt_app, tmp_path: Path) -> None:
    flow = FakeCaptureFlow()
    pipeline = FakePipeline(accept=False)
    settings = Settings(hotkey=TEST_A, notifications=True)
    controller, tray, service, hotkey, path = _make_controller(
        qt_app, tmp_path, settings, capture_flow=flow, pipeline=pipeline
    )
    try:
        controller.start()
        flow.selection_made.emit(object())
        assert tray.messages == []
    finally:
        controller.shutdown()
