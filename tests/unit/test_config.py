from __future__ import annotations

import json
from pathlib import Path

from snaptext.config import (
    SCHEMA_VERSION,
    Settings,
    load_settings,
    save_settings,
)


def test_defaults_match_locked_decisions() -> None:
    s = Settings()
    assert s.hotkey == "ctrl+alt+t"
    assert s.ocr_engine == "windows"
    assert s.preprocess_variant == "basic"
    assert s.history_max_entries == 100
    assert s.history_max_age_days == 30
    assert s.store_thumbnails is False
    assert s.private_clipboard is False
    assert s.launch_at_startup is False
    assert s.close_to_tray is True
    assert s.minimize_to_tray is True
    assert s.perf_log is False


def test_missing_file_returns_defaults(tmp_path: Path) -> None:
    assert load_settings(tmp_path / "missing.json") == Settings()


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    original = Settings(
        hotkey="ctrl+shift+x",
        ocr_engine="tesseract",
        ocr_language="en-GB",
        tesseract_lang="deu",
        tesseract_cmd=r"C:\Tools\tesseract.exe",
        tesseract_psm=4,
        preprocess_variant="threshold",
        keep_layout=True,
        private_clipboard=True,
        launch_at_startup=True,
        notifications=False,
        theme="dark",
        history_enabled=False,
        history_max_entries=25,
        history_max_age_days=7,
        store_thumbnails=True,
        close_to_tray=False,
        minimize_to_tray=False,
        perf_log=True,
    )
    save_settings(original, path)
    assert load_settings(path) == original
    assert not (tmp_path / ".settings.json.tmp").exists()


def test_saved_json_has_schema_version(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    save_settings(Settings(), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema_version"] == SCHEMA_VERSION
    assert data["ocr_engine"] == "windows"


def test_malformed_json_returns_defaults(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{not valid json", encoding="utf-8")
    assert load_settings(path) == Settings()


def test_non_object_json_returns_defaults(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")
    assert load_settings(path) == Settings()


def test_invalid_values_are_coerced_to_defaults(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps(
            {
                "hotkey": "   ",
                "ocr_engine": "magic",
                "tesseract_cmd": "",
                "tesseract_psm": 99,
                "preprocess_variant": "sharpen",
                "theme": "neon",
                "history_max_entries": 0,
                "history_max_age_days": -5,
                "keep_layout": "yes",
                "notifications": 0,
                "close_to_tray": "no",
                "minimize_to_tray": 1,
                "unknown_future_key": 123,
            }
        ),
        encoding="utf-8",
    )
    assert load_settings(path) == Settings()


def test_partial_valid_values_are_kept(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"hotkey": " ctrl+alt+x ", "ocr_engine": "tesseract", "theme": "light"}),
        encoding="utf-8",
    )
    s = load_settings(path)
    assert s.hotkey == "ctrl+alt+x"
    assert s.ocr_engine == "tesseract"
    assert s.theme == "light"
    assert s.history_max_entries == 100


def test_corrupt_file_log_does_not_raise(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("nonsense", encoding="utf-8")
    assert load_settings(path) == Settings()
