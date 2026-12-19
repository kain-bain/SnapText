"""Application bootstrap: logging, single instance, tray placeholder."""

from __future__ import annotations

import logging
import sys

from snaptext.logging_setup import setup_logging

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    setup_logging()

    # Imported lazily so the non-UI core works on machines without PySide6.
    from PySide6.QtWidgets import QApplication

    from snaptext.single_instance import SingleInstanceGuard
    from snaptext.ui.tray import TrayIcon

    app = QApplication.instance() or QApplication(args)
    app.setApplicationName("SnapText")
    app.setOrganizationName("SnapText")
    app.setQuitOnLastWindowClosed(False)

    guard = SingleInstanceGuard()
    if not guard.try_start():
        logger.info("another SnapText instance is already running")
        return 0

    tray = TrayIcon(app)
    tray.show()
    guard.activated.connect(
        lambda: tray.showMessage("SnapText", "SnapText is already running in the system tray.")
    )

    try:
        logger.info("SnapText started")
        return app.exec()
    finally:
        logger.info("SnapText exiting")
        tray.hide()
        guard.close()


if __name__ == "__main__":
    raise SystemExit(main())
