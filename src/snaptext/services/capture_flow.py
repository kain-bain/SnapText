"""Capture-to-overlay flow with hotkey-to-overlay latency instrumentation."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from PySide6.QtCore import QObject, Signal

from snaptext.core.capture import CaptureFrame, CaptureService, SelectionResult
from snaptext.ui.overlay import OverlaySession

logger = logging.getLogger(__name__)

OverlayFactory = Callable[[CaptureFrame], Any]
Clock = Callable[[], float]
LatencySink = Callable[[float], None]


class CaptureFlow(QObject):
    """Grabs the frozen desktop once, shows the selection overlays, and reports.

    ``hotkey_at`` is the ``perf_counter()`` timestamp captured when the hotkey
    fired. The hotkey-to-overlay latency is measured from ``hotkey_at`` to the
    first overlay paint and recorded in the log (and optionally to ``latency_sink``).
    """

    selection_made = Signal(object)  # SelectionResult
    cancelled = Signal()
    overlay_latency_ms = Signal(float)
    error = Signal(str)

    def __init__(
        self,
        capture_service: CaptureService | None = None,
        *,
        overlay_factory: OverlayFactory | None = None,
        clock: Clock = time.perf_counter,
        latency_sink: LatencySink | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._capture = capture_service or CaptureService()
        self._overlay_factory = overlay_factory or OverlaySession
        self._clock = clock
        self._latency_sink = latency_sink
        self._session: Any | None = None
        self._pending_latency_start: float | None = None
        self._session_hotkey_at: float | None = None
        self._session_overlay_latency_ms: float | None = None
        self._last_latency_ms: float | None = None

    @property
    def active(self) -> bool:
        return self._session is not None

    @property
    def last_latency_ms(self) -> float | None:
        return self._last_latency_ms

    def start(self, hotkey_at: float | None = None) -> bool:
        """Capture the virtual desktop and show the overlays.

        Returns ``False`` when a selection is already in progress, capture
        fails, or overlays cannot be created. Errors are emitted via ``error``.
        """
        if self._session is not None:
            return False
        explicit_hotkey_at = hotkey_at
        if hotkey_at is None:
            hotkey_at = self._clock()

        try:
            frame = self._capture.grab_virtual_desktop()
        except Exception as exc:
            self._report_error(f"Could not capture the screen: {exc}")
            return False

        try:
            session = self._overlay_factory(frame)
        except Exception as exc:
            self._report_error(f"Could not show the selection overlay: {exc}")
            return False

        self._session = session
        self._session_hotkey_at = explicit_hotkey_at
        self._pending_latency_start = float(hotkey_at)
        self._session_overlay_latency_ms = None
        session.selected.connect(self._on_selected)
        session.cancelled.connect(self._on_cancelled)
        session.first_painted.connect(self._on_first_painted)
        try:
            session.start()
        except Exception as exc:
            self._clear_session()
            try:
                session.cancel()
            except Exception:
                pass
            self._report_error(f"Could not show the selection overlay: {exc}")
            return False
        return True

    def cancel(self) -> None:
        """Cancel any active selection and close its overlays."""
        session = self._session
        if session is None:
            return
        session.cancel()
        if self._session is session:
            self._clear_session()
            self.cancelled.emit()

    def close(self) -> None:
        self.cancel()

    def _clear_session(self) -> None:
        self._session = None
        self._pending_latency_start = None
        self._session_hotkey_at = None
        self._session_overlay_latency_ms = None

    def _on_first_painted(self) -> None:
        if self._session is None or self._pending_latency_start is None:
            return
        latency_ms = max(0.0, (self._clock() - self._pending_latency_start) * 1000.0)
        self._pending_latency_start = None
        self._last_latency_ms = latency_ms
        self._session_overlay_latency_ms = latency_ms
        logger.info("hotkey -> overlay visible: %.1f ms", latency_ms)
        if self._latency_sink is not None:
            try:
                self._latency_sink(latency_ms)
            except Exception:
                logger.exception("overlay latency sink failed")
        self.overlay_latency_ms.emit(latency_ms)

    def _on_selected(self, selection: Any) -> None:
        if self._session is None:
            return
        hotkey_at = self._session_hotkey_at
        overlay_latency_ms = self._session_overlay_latency_ms
        released_at = self._clock()
        if isinstance(selection, SelectionResult):
            selection = replace(
                selection,
                hotkey_at=hotkey_at,
                released_at=released_at,
                overlay_latency_ms=overlay_latency_ms,
            )
        self._clear_session()
        self.selection_made.emit(selection)

    def _on_cancelled(self) -> None:
        if self._session is None:
            return
        self._clear_session()
        self.cancelled.emit()

    def _report_error(self, message: str) -> None:
        logger.error("%s", message)
        self.error.emit(message)
