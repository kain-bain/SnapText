from __future__ import annotations

import os
import time
import uuid

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication  # noqa: E402

from snaptext.single_instance import SingleInstanceGuard, default_server_name  # noqa: E402


@pytest.fixture(scope="module")
def qt_app():
    app = QCoreApplication.instance() or QCoreApplication([])
    yield app


def test_default_server_name_contains_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USERNAME", "tester")
    assert default_server_name() == "SnapText-single-instance-tester"


def test_second_instance_is_rejected_and_notifies_first(qt_app) -> None:
    name = f"SnapText-test-{os.getpid()}-{uuid.uuid4().hex}"
    first = SingleInstanceGuard(name)
    second = SingleInstanceGuard(name)
    activated: list[bool] = []
    first.activated.connect(lambda: activated.append(True))

    try:
        assert first.try_start() is True
        assert second.try_start() is False
        deadline = time.monotonic() + 2
        while not activated and time.monotonic() < deadline:
            qt_app.processEvents()
            time.sleep(0.01)
        assert activated == [True]
    finally:
        second.close()
        first.close()


def test_server_name_can_be_restarted(qt_app) -> None:
    name = f"SnapText-test-{os.getpid()}-{uuid.uuid4().hex}"
    first = SingleInstanceGuard(name)
    assert first.try_start() is True
    first.close()

    again = SingleInstanceGuard(name)
    try:
        assert again.try_start() is True
    finally:
        again.close()
