from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def qt_app():
    """One shared QApplication for all Qt-dependent test modules."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(["pytest"])
    yield app
