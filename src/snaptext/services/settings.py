"""Runtime settings: load, persist, and notify listeners of changes."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from snaptext.config import Settings, load_settings, save_settings


class SettingsService(QObject):
    """Holds the current :class:`Settings` and persists updates atomically."""

    changed = Signal(object)

    def __init__(self, path: str | Path | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._path = Path(path) if path is not None else None
        self._settings = load_settings(self._path)

    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def path(self) -> Path | None:
        return self._path

    def reload(self) -> Settings:
        """Reload from disk; emit :attr:`changed` if the content differs."""
        loaded = load_settings(self._path)
        if loaded != self._settings:
            self._settings = loaded
            self.changed.emit(loaded)
        return self._settings

    def update(self, new_settings: Settings) -> bool:
        """Persist ``new_settings`` and emit :attr:`changed` if different.

        Returns ``True`` when the settings changed.
        """
        if new_settings == self._settings:
            return False
        save_settings(new_settings, self._path)
        self._settings = new_settings
        self.changed.emit(new_settings)
        return True

    def update_fields(self, **changes: Any) -> Settings:
        """Return updated settings after applying named field changes."""
        self.update(replace(self._settings, **changes))
        return self._settings
