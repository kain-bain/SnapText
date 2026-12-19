"""Filesystem locations for SnapText data, configuration and logs.

Windows uses the roaming profile for settings and the local profile for data
(logs, history database). Other platforms use XDG-style locations so the core
can be developed and tested outside Windows.

Each location can be overridden with an environment variable, which tests and
developer tooling rely on:
    SNAPTEXT_CONFIG_DIR, SNAPTEXT_DATA_DIR, SNAPTEXT_LOG_DIR
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "SnapText"
CONFIG_FILE_NAME = "settings.json"
DATABASE_FILE_NAME = "history.db"
LOG_FILE_NAME = "snaptext.log"
PERF_LOG_FILE_NAME = "perf.jsonl"


def _home() -> Path:
    return Path.home()


def _windows_base(env_name: str, fallback_parts: tuple[str, ...]) -> Path:
    raw = os.environ.get(env_name)
    if raw:
        return Path(raw)
    return _home().joinpath(*fallback_parts)


def config_dir() -> Path:
    """Directory that holds ``settings.json``."""
    override = os.environ.get("SNAPTEXT_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = _windows_base("APPDATA", ("AppData", "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or _home() / ".config")
    return base / APP_DIR_NAME


def data_dir() -> Path:
    """Directory for application data (history database, icon cache)."""
    override = os.environ.get("SNAPTEXT_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = _windows_base("LOCALAPPDATA", ("AppData", "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or _home() / ".local" / "share")
    return base / APP_DIR_NAME


def log_dir() -> Path:
    """Directory for rotating log files."""
    override = os.environ.get("SNAPTEXT_LOG_DIR")
    if override:
        return Path(override).expanduser()
    return data_dir() / "logs"


def config_file() -> Path:
    return config_dir() / CONFIG_FILE_NAME


def database_file() -> Path:
    return data_dir() / DATABASE_FILE_NAME


def log_file() -> Path:
    return log_dir() / LOG_FILE_NAME


def perf_log_file() -> Path:
    """Optional local-only JSON Lines performance log."""
    return data_dir() / PERF_LOG_FILE_NAME


def ensure_dir(path: Path) -> Path:
    """Create ``path`` (and parents) if needed and return it."""
    path.mkdir(parents=True, exist_ok=True)
    return path
