from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest

from snaptext.services import startup
from snaptext.services.startup import (
    StartupError,
    build_launch_command,
    is_enabled,
    read_command,
)


def test_build_launch_command_frozen_quotes_executable(tmp_path: Path) -> None:
    exe = tmp_path / "SnapText.exe"
    assert build_launch_command(str(exe), frozen=True) == f'"{exe}"'


def test_build_launch_command_prefers_pythonw(tmp_path: Path) -> None:
    python = tmp_path / "python.exe"
    pythonw = tmp_path / "pythonw.exe"
    python.write_bytes(b"")
    assert build_launch_command(str(python), frozen=False) == f'"{python}" -m snaptext'

    pythonw.write_bytes(b"")
    assert build_launch_command(str(python), frozen=False) == f'"{pythonw}" -m snaptext'


def test_build_launch_command_falls_back_when_pythonw_missing(tmp_path: Path) -> None:
    python = tmp_path / "python.exe"
    assert build_launch_command(str(python), frozen=False) == f'"{python}" -m snaptext'


@pytest.mark.skipif(sys.platform == "win32", reason="non-Windows guard")
def test_startup_requires_windows(tmp_path: Path) -> None:
    value_name = f"SnapText-test-{uuid.uuid4().hex}"
    with pytest.raises(StartupError):
        startup.apply(True, command='"C:\\fake\\SnapText.exe"', value_name=value_name)
    assert read_command(value_name) is None
    assert is_enabled(value_name) is False
    assert startup.reconcile(True, value_name=value_name) is False


@pytest.mark.skipif(sys.platform != "win32", reason="registry tests run on Windows")
def test_registry_round_trip_with_unique_value_name() -> None:
    value_name = f"SnapText-test-{uuid.uuid4().hex}"
    command = f'"{Path(sys.executable)}" -m snaptext'
    updated_command = command + " --test"
    try:
        start = startup.reconcile(True, command=command, value_name=value_name)
        assert start is True
        assert read_command(value_name) == command
        assert is_enabled(value_name) is True

        assert startup.reconcile(True, command=command, value_name=value_name) is False

        assert startup.reconcile(True, command=updated_command, value_name=value_name) is True
        assert read_command(value_name) == updated_command

        assert startup.apply(True, command=command, value_name=value_name) is None
        assert read_command(value_name) == command

        assert startup.reconcile(False, value_name=value_name) is True
        assert read_command(value_name) is None
        assert startup.reconcile(False, value_name=value_name) is False
    finally:
        startup.apply(False, value_name=value_name)
        assert read_command(value_name) is None
