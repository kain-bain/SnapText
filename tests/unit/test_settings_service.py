from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from snaptext.config import Settings, load_settings, save_settings  # noqa: E402
from snaptext.services.settings import SettingsService  # noqa: E402


def test_missing_file_starts_with_defaults(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    service = SettingsService(path)
    assert service.settings == Settings()
    assert service.path == path
    assert not path.exists()


def test_update_persists_and_emits_changed(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    service = SettingsService(path)
    emitted: list[Settings] = []
    service.changed.connect(lambda settings: emitted.append(settings))

    new_settings = Settings(hotkey="ctrl+alt+y", theme="dark")
    assert service.update(new_settings) is True
    assert service.settings == new_settings
    assert load_settings(path) == new_settings
    assert emitted == [new_settings]


def test_update_with_same_settings_is_noop(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    service = SettingsService(path)
    emitted: list[Settings] = []
    service.changed.connect(lambda settings: emitted.append(settings))

    assert service.update(Settings()) is False
    assert not path.exists()
    assert emitted == []


def test_update_fields_replaces_named_fields(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    service = SettingsService(path)
    result = service.update_fields(theme="dark", minimize_to_tray=False)

    assert result.theme == "dark"
    assert result.minimize_to_tray is False
    assert result.hotkey == Settings().hotkey
    assert load_settings(path) == result


def test_reload_picks_up_external_changes(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    service = SettingsService(path)
    emitted: list[Settings] = []
    service.changed.connect(lambda settings: emitted.append(settings))

    external = Settings(theme="light", hotkey="ctrl+alt+j")
    save_settings(external, path)

    assert service.reload() == external
    assert emitted == [external]
    assert service.reload() == external
    assert emitted == [external]
