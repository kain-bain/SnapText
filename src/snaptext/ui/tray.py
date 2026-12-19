"""System tray placeholder (full tray menu arrives in Phase 2)."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication, QMenu, QStyle, QSystemTrayIcon


class TrayIcon(QSystemTrayIcon):
    """Minimal tray icon with a Quit action; expanded in Phase 2."""

    def __init__(self, app: QApplication) -> None:
        icon = app.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        super().__init__(icon, app)
        self._app = app
        self.setToolTip("SnapText")
        self._menu = QMenu()
        quit_action = self._menu.addAction("Quit")
        quit_action.triggered.connect(app.quit)
        self.setContextMenu(self._menu)
