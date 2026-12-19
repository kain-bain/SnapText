"""Application settings: defaults, validation, and JSON persistence.

Defaults follow the locked decisions in ``implementation.md``:
Windows OCR by default (Tesseract optional), text-only history with thumbnails
opt-in, retention 100 entries / 30 days.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from snaptext import paths
from snaptext.core.preprocess import VARIANTS

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
ENGINE_CHOICES = ("windows", "tesseract")
THEME_CHOICES = ("system", "light", "dark")
DEFAULT_HOTKEY = "ctrl+alt+t"


@dataclass
class Settings:
    """User-configurable options. All fields have safe defaults."""

    hotkey: str = DEFAULT_HOTKEY
    ocr_engine: str = "windows"
    ocr_language: str = "en-US"
    tesseract_lang: str = "eng"
    tesseract_cmd: str | None = None
    tesseract_psm: int = 6
    preprocess_variant: str = "basic"
    keep_layout: bool = False
    private_clipboard: bool = False
    launch_at_startup: bool = False
    notifications: bool = True
    theme: str = "system"
    history_enabled: bool = True
    history_max_entries: int = 100
    history_max_age_days: int = 30
    store_thumbnails: bool = False
    close_to_tray: bool = True
    minimize_to_tray: bool = True
    perf_log: bool = False


def _str(value: Any, default: str) -> str:
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned:
            return cleaned
    return default


def _choice(value: Any, choices: tuple[str, ...], default: str) -> str:
    if isinstance(value, str) and value in choices:
        return value
    return default


def _bool(value: Any, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _int(value: Any, default: int, *, minimum: int, maximum: int) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and minimum <= value <= maximum:
        return value
    return default


def _optional_str(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    return None


def _coerce_settings(data: dict[str, Any]) -> Settings:
    defaults = Settings()
    return Settings(
        hotkey=_str(data.get("hotkey"), defaults.hotkey),
        ocr_engine=_choice(data.get("ocr_engine"), ENGINE_CHOICES, defaults.ocr_engine),
        ocr_language=_str(data.get("ocr_language"), defaults.ocr_language),
        tesseract_lang=_str(data.get("tesseract_lang"), defaults.tesseract_lang),
        tesseract_cmd=_optional_str(data.get("tesseract_cmd")),
        tesseract_psm=_int(
            data.get("tesseract_psm"), defaults.tesseract_psm, minimum=0, maximum=13
        ),
        preprocess_variant=_choice(
            data.get("preprocess_variant"), VARIANTS, defaults.preprocess_variant
        ),
        keep_layout=_bool(data.get("keep_layout"), defaults.keep_layout),
        private_clipboard=_bool(data.get("private_clipboard"), defaults.private_clipboard),
        launch_at_startup=_bool(data.get("launch_at_startup"), defaults.launch_at_startup),
        notifications=_bool(data.get("notifications"), defaults.notifications),
        theme=_choice(data.get("theme"), THEME_CHOICES, defaults.theme),
        history_enabled=_bool(data.get("history_enabled"), defaults.history_enabled),
        history_max_entries=_int(
            data.get("history_max_entries"),
            defaults.history_max_entries,
            minimum=1,
            maximum=10000,
        ),
        history_max_age_days=_int(
            data.get("history_max_age_days"),
            defaults.history_max_age_days,
            minimum=1,
            maximum=3650,
        ),
        store_thumbnails=_bool(data.get("store_thumbnails"), defaults.store_thumbnails),
        close_to_tray=_bool(data.get("close_to_tray"), defaults.close_to_tray),
        minimize_to_tray=_bool(data.get("minimize_to_tray"), defaults.minimize_to_tray),
        perf_log=_bool(data.get("perf_log"), defaults.perf_log),
    )


def _migrate(data: dict[str, Any]) -> dict[str, Any]:
    """Hook for future settings-schema migrations."""
    version = data.get("schema_version", SCHEMA_VERSION)
    if isinstance(version, int) and version > SCHEMA_VERSION:
        logger.warning(
            "settings schema version %s is newer than supported version %s; "
            "unknown settings will be ignored",
            version,
            SCHEMA_VERSION,
        )
    return data


def load_settings(path: str | Path | None = None) -> Settings:
    """Load settings from JSON; never raises on missing/corrupt files."""
    target = Path(path) if path is not None else paths.config_file()
    try:
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Settings()
    except OSError as exc:
        logger.warning("could not read settings file %s: %s", target, exc)
        return Settings()

    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning("ignoring malformed settings file %s", target)
        return Settings()

    if not isinstance(data, dict):
        logger.warning("ignoring settings file %s: expected a JSON object", target)
        return Settings()

    return _coerce_settings(_migrate(data))


def save_settings(settings: Settings, path: str | Path | None = None) -> Path:
    """Write settings atomically (temp file + replace) and return the path."""
    target = Path(path) if path is not None else paths.config_file()
    target.parent.mkdir(parents=True, exist_ok=True)

    payload: dict[str, Any] = {"schema_version": SCHEMA_VERSION}
    payload.update(asdict(settings))

    temp = target.with_name(f".{target.name}.tmp")
    temp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(target)
    return target
