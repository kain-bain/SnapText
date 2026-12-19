"""Optional local-only performance log (JSON Lines).

The log is opt-in via ``Settings.perf_log`` and stays entirely on the local
machine. Writing failures are logged and never interrupt an extraction.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from snaptext import paths

logger = logging.getLogger(__name__)


class PerfLog:
    """Appends timestamped timing records as one JSON object per line."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = Path(path) if path is not None else None
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path if self._path is not None else paths.perf_log_file()

    def record(self, event: str, data: Mapping[str, Any]) -> None:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "event": event,
        }
        for key, value in data.items():
            if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
                payload[key] = value
            elif isinstance(value, float):
                payload[key] = round(value, 2)
            else:
                payload[key] = str(value)

        target = self.path
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps(payload, ensure_ascii=False) + "\n"
            with self._lock, target.open("a", encoding="utf-8") as handle:
                handle.write(line)
        except OSError as exc:
            logger.warning("could not write performance log %s: %s", target, exc)


__all__ = ["PerfLog"]
