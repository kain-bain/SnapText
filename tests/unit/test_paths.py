from __future__ import annotations

from pathlib import Path

import pytest

from snaptext import paths


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in (
        "SNAPTEXT_CONFIG_DIR",
        "SNAPTEXT_DATA_DIR",
        "SNAPTEXT_LOG_DIR",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "APPDATA",
        "LOCALAPPDATA",
    ):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_env_overrides_take_precedence(tmp_path: Path, clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("SNAPTEXT_CONFIG_DIR", str(tmp_path / "cfg"))
    clean_env.setenv("SNAPTEXT_DATA_DIR", str(tmp_path / "data"))
    clean_env.setenv("SNAPTEXT_LOG_DIR", str(tmp_path / "logs"))

    assert paths.config_dir() == tmp_path / "cfg"
    assert paths.data_dir() == tmp_path / "data"
    assert paths.log_dir() == tmp_path / "logs"
    assert paths.config_file() == tmp_path / "cfg" / "settings.json"
    assert paths.database_file() == tmp_path / "data" / "history.db"
    assert paths.log_file() == tmp_path / "logs" / "snaptext.log"
    assert paths.perf_log_file() == tmp_path / "data" / "perf.jsonl"


def test_xdg_locations_on_linux(tmp_path: Path, clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setattr(paths.sys, "platform", "linux")
    clean_env.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    clean_env.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))

    assert paths.config_dir() == tmp_path / "xdg-config" / "SnapText"
    assert paths.data_dir() == tmp_path / "xdg-data" / "SnapText"
    assert paths.log_dir() == tmp_path / "xdg-data" / "SnapText" / "logs"


def test_windows_locations(tmp_path: Path, clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setattr(paths.sys, "platform", "win32")
    appdata = tmp_path / "roaming"
    localappdata = tmp_path / "local"
    clean_env.setenv("APPDATA", str(appdata))
    clean_env.setenv("LOCALAPPDATA", str(localappdata))

    assert paths.config_dir() == appdata / "SnapText"
    assert paths.data_dir() == localappdata / "SnapText"
    assert paths.log_dir() == localappdata / "SnapText" / "logs"


def test_ensure_dir_creates_nested(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b"
    assert paths.ensure_dir(target) == target
    assert target.is_dir()
