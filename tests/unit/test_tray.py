from __future__ import annotations

from dataclasses import replace

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QObject  # noqa: E402
from PySide6.QtGui import QCloseEvent  # noqa: E402
from PySide6.QtWidgets import QSystemTrayIcon, QWidget  # noqa: E402

from snaptext.config import Settings  # noqa: E402
from snaptext.ui.tray import TrayIcon, TrayWindowBehavior  # noqa: E402


class NotifyingTray(TrayIcon):
    def __init__(self, app) -> None:
        super().__init__(app)
        self.messages: list[tuple] = []

    def showMessage(self, *args) -> None:  # type: ignore[override]
        self.messages.append(args)


class MinimizableWidget(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.minimized = False

    def isMinimized(self) -> bool:  # type: ignore[override]
        return self.minimized


def test_menu_has_expected_actions_and_default_states(qt_app) -> None:
    tray = TrayIcon(qt_app)
    actions = tray.contextMenu().actions()
    texts = [action.text() for action in actions if not action.isSeparator()]
    assert texts == ["Capture", "Open", "Settings", "Quit"]
    assert any(action.isSeparator() for action in actions)
    assert tray.capture_action.isEnabled()
    assert not tray.open_action.isEnabled()
    assert not tray.settings_action.isEnabled()
    assert tray.quit_action.isEnabled()


def test_availability_setters_enable_open_and_settings(qt_app) -> None:
    tray = TrayIcon(qt_app)
    tray.set_open_available(True)
    assert tray.open_action.isEnabled()
    tray.set_open_available(False)
    assert not tray.open_action.isEnabled()

    tray.set_settings_available(True)
    assert tray.settings_action.isEnabled()
    tray.set_settings_available(False)
    assert not tray.settings_action.isEnabled()

    available = TrayIcon(qt_app, open_available=True, settings_available=True)
    assert available.open_action.isEnabled()
    assert available.settings_action.isEnabled()


def test_busy_disables_capture_until_clear(qt_app) -> None:
    tray = TrayIcon(qt_app)
    fired: list[bool] = []
    tray.capture_requested.connect(lambda: fired.append(True))

    tray.set_busy(True)
    assert tray.busy is True
    assert not tray.capture_action.isEnabled()
    assert "processing" in tray.toolTip()
    tray.capture_action.trigger()
    assert fired == []

    tray.set_busy(False)
    assert tray.busy is False
    assert tray.capture_action.isEnabled()
    assert tray.toolTip() == "SnapText"
    tray.capture_action.trigger()
    assert fired == [True]


def test_menu_actions_emit_capture_open_and_settings(qt_app) -> None:
    tray = TrayIcon(qt_app, open_available=True, settings_available=True)
    events: list[str] = []
    tray.capture_requested.connect(lambda: events.append("capture"))
    tray.open_requested.connect(lambda: events.append("open"))
    tray.settings_requested.connect(lambda: events.append("settings"))

    tray.capture_action.trigger()
    tray.open_action.trigger()
    tray.settings_action.trigger()
    assert events == ["capture", "open", "settings"]


def test_left_click_and_double_click_open(qt_app) -> None:
    tray = TrayIcon(qt_app)
    opened: list[bool] = []
    tray.open_requested.connect(lambda: opened.append(True))

    tray.activated.emit(QSystemTrayIcon.ActivationReason.Context)
    assert opened == []
    tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
    tray.activated.emit(QSystemTrayIcon.ActivationReason.DoubleClick)
    assert opened == [True, True]


def test_close_to_tray_hides_window_and_notifies(qt_app) -> None:
    tray = NotifyingTray(qt_app)
    window = QWidget()
    window.show()
    assert window.isVisible()
    behavior = TrayWindowBehavior(window, tray, Settings(close_to_tray=True))

    event = QCloseEvent()
    assert behavior.eventFilter(window, event) is True
    assert not event.isAccepted()
    assert not window.isVisible()
    assert len(tray.messages) == 1
    assert "system tray" in tray.messages[0][1]


def test_close_without_close_to_tray_is_not_intercepted(qt_app) -> None:
    tray = NotifyingTray(qt_app)
    window = QWidget()
    window.show()
    behavior = TrayWindowBehavior(window, tray, Settings(close_to_tray=False))

    event = QCloseEvent()
    assert behavior.eventFilter(window, event) is False
    assert event.isAccepted()
    assert window.isVisible()
    assert tray.messages == []


def test_behavior_reads_live_settings_provider(qt_app) -> None:
    tray = NotifyingTray(qt_app)
    window = QWidget()
    window.show()
    settings = Settings(close_to_tray=True)
    behavior = TrayWindowBehavior(window, tray, lambda: settings)

    first = QCloseEvent()
    assert behavior.eventFilter(window, first) is True
    assert not window.isVisible()

    settings = replace(settings, close_to_tray=False)
    second = QCloseEvent()
    assert behavior.eventFilter(window, second) is False
    assert second.isAccepted()


def test_minimize_to_tray_hook(qt_app) -> None:
    tray = NotifyingTray(qt_app)
    window = MinimizableWidget()
    window.minimized = True
    window.show()
    behavior = TrayWindowBehavior(window, tray, Settings(minimize_to_tray=True))

    event = QEvent(QEvent.Type.WindowStateChange)
    assert behavior.eventFilter(window, event) is True
    assert not window.isVisible()
    assert len(tray.messages) == 1


def test_minimize_hook_disabled_leaves_window_alone(qt_app) -> None:
    tray = NotifyingTray(qt_app)
    window = MinimizableWidget()
    window.minimized = True
    window.show()
    behavior = TrayWindowBehavior(window, tray, Settings(minimize_to_tray=False))

    event = QEvent(QEvent.Type.WindowStateChange)
    assert behavior.eventFilter(window, event) is False
    assert window.isVisible()
    assert tray.messages == []


def test_behavior_ignores_other_objects(qt_app) -> None:
    tray = NotifyingTray(qt_app)
    window = QWidget()
    behavior = TrayWindowBehavior(window, tray, Settings())
    assert behavior.eventFilter(QObject(), QCloseEvent()) is False
