"""System tray icon, menu, and close/minimize-to-tray behavior."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Signal
from PySide6.QtWidgets import QApplication, QMenu, QStyle, QSystemTrayIcon, QWidget

from snaptext.config import Settings


class TrayIcon(QSystemTrayIcon):
    """Tray icon with Capture, Open, Settings and Quit actions.

    Capture is disabled while :meth:`set_busy` is true. Open and Settings
    start disabled until the corresponding windows exist; later phases enable
    them via :meth:`set_open_available` and :meth:`set_settings_available`.
    """

    capture_requested = Signal()
    open_requested = Signal()
    settings_requested = Signal()

    def __init__(
        self,
        app: QApplication,
        *,
        open_available: bool = False,
        settings_available: bool = False,
    ) -> None:
        icon = app.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        super().__init__(icon, app)
        self._app = app
        self._busy = False
        self.setToolTip("SnapText")

        self._menu = QMenu()
        self.capture_action = self._menu.addAction("Capture")
        self.capture_action.triggered.connect(lambda _checked=False: self.capture_requested.emit())
        self.open_action = self._menu.addAction("Open")
        self.open_action.triggered.connect(lambda _checked=False: self.open_requested.emit())
        self.settings_action = self._menu.addAction("Settings")
        self.settings_action.triggered.connect(
            lambda _checked=False: self.settings_requested.emit()
        )
        self._menu.addSeparator()
        self.quit_action = self._menu.addAction("Quit")
        self.quit_action.triggered.connect(app.quit)
        self.setContextMenu(self._menu)

        self.set_open_available(open_available)
        self.set_settings_available(settings_available)
        self.activated.connect(self._on_activated)

    @property
    def busy(self) -> bool:
        return self._busy

    def set_busy(self, busy: bool) -> None:
        """Disable Capture while an extraction is in progress."""
        self._busy = bool(busy)
        self.capture_action.setEnabled(not self._busy)
        self.setToolTip("SnapText — processing…" if self._busy else "SnapText")

    def set_open_available(self, available: bool) -> None:
        self.open_action.setEnabled(bool(available))

    def set_settings_available(self, available: bool) -> None:
        self.settings_action.setEnabled(bool(available))

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.open_requested.emit()


class TrayWindowBehavior(QObject):
    """Routes a window's close/minimize actions to the tray per current settings.

    ``settings`` may be a :class:`Settings` snapshot or a callable returning the
    current settings (for live updates when the user changes preferences).
    """

    def __init__(
        self,
        window: QWidget,
        tray: TrayIcon,
        settings: Settings | Callable[[], Settings],
    ) -> None:
        super().__init__(window)
        self._window = window
        self._tray = tray
        self._get_settings: Callable[[], Settings] = (
            settings if callable(settings) else (lambda: settings)
        )
        window.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        window = getattr(self, "_window", None)
        if window is None or watched is not window:
            return False
        get_settings = getattr(self, "_get_settings", None)
        if get_settings is None:
            return False
        settings = get_settings()
        if event.type() == QEvent.Type.Close and settings.close_to_tray:
            event.ignore()
            window.hide()
            self._notify()
            return True
        if (
            event.type() == QEvent.Type.WindowStateChange
            and settings.minimize_to_tray
            and window.isMinimized()
        ):
            window.hide()
            self._notify()
            return True
        return False

    def _notify(self) -> None:
        tray = getattr(self, "_tray", None)
        if tray is None:
            return
        tray.showMessage(
            "SnapText",
            "SnapText is still running in the system tray.",
            QSystemTrayIcon.MessageIcon.Information,
            3000,
        )
