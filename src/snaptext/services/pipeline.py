"""Capture → crop → preprocess → OCR → clipboard orchestration.

``CaptureFlow`` captures the frozen desktop and crops the user's selection on
the GUI thread. :class:`PipelineService` takes that cropped :class:`SelectionResult`,
runs preprocessing and OCR on a ``QThreadPool`` worker so the UI stays
responsive, then copies the recognized text to the clipboard on the GUI thread.
Every stage is timed for the end-to-end latency log/perf log.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from snaptext.config import Settings
from snaptext.core.capture import SelectionResult
from snaptext.core.clipboard import ClipboardService
from snaptext.core.layout import clean_text
from snaptext.core.ocr import OcrEngine, OcrEngineUnavailable, create_engine
from snaptext.core.preprocess import preprocess
from snaptext.services.perf import PerfLog

logger = logging.getLogger(__name__)

Clock = Callable[[], float]
EngineFactory = Callable[[Settings], OcrEngine]


@dataclass(frozen=True)
class ExtractionTimings:
    """Stage timings for one extraction attempt (all values in milliseconds)."""

    queue_ms: float | None = None
    preprocess_ms: float | None = None
    engine_ms: float | None = None
    ocr_ms: float | None = None
    clipboard_ms: float | None = None
    hotkey_to_overlay_ms: float | None = None
    hotkey_to_selection_ms: float | None = None
    selection_to_complete_ms: float | None = None
    hotkey_to_complete_ms: float | None = None

    def as_dict(self) -> dict[str, float | None]:
        return asdict(self)


@dataclass(frozen=True)
class ExtractionResult:
    """A non-failed extraction result (``text == ""`` means nothing recognized)."""

    text: str
    timings: ExtractionTimings

    @property
    def empty(self) -> bool:
        return not self.text


@dataclass(frozen=True)
class _WorkerOutcome:
    text: str | None = None
    error: str | None = None
    started_at: float | None = None
    finished_at: float | None = None
    preprocess_ms: float | None = None
    engine_ms: float | None = None
    ocr_ms: float | None = None


def build_engine(settings: Settings) -> OcrEngine:
    """Create the configured OCR engine."""
    if settings.ocr_engine == "windows":
        return create_engine(
            "windows",
            lang_tag=settings.ocr_language,
            keep_layout=settings.keep_layout,
        )
    if settings.ocr_engine == "tesseract":
        return create_engine(
            "tesseract",
            lang=settings.tesseract_lang,
            psm=settings.tesseract_psm,
            cmd=settings.tesseract_cmd,
            keep_layout=settings.keep_layout,
        )
    raise ValueError(f"unknown OCR engine {settings.ocr_engine!r}")


def _unavailable_message(settings: Settings, exc: Exception) -> str:
    if settings.ocr_engine == "windows":
        return (
            f"Windows OCR is unavailable for language {settings.ocr_language!r} ({exc}). "
            "Install that language pack in Windows Settings or switch to Tesseract in Settings."
        )
    if settings.ocr_engine == "tesseract":
        return (
            f"Tesseract OCR is unavailable ({exc}). Check the Tesseract path and "
            f"language {settings.tesseract_lang!r} in Settings, or switch to Windows OCR."
        )
    return f"OCR engine {settings.ocr_engine!r} is unavailable: {exc}"


def _elapsed_ms(start: float | None, end: float | None) -> float | None:
    if start is None or end is None:
        return None
    return max(0.0, (end - start) * 1000.0)


def run_worker(
    image: Any,
    settings: Settings,
    *,
    engine_factory: EngineFactory = build_engine,
    clock: Clock = time.perf_counter,
) -> _WorkerOutcome:
    """Preprocess and OCR one crop. Runs on a worker thread; never touches Qt UI."""
    started = clock()
    preprocess_started = started
    try:
        prepared = preprocess(image, settings.preprocess_variant)
    except Exception as exc:
        finished = clock()
        return _WorkerOutcome(
            error=f"Could not process the captured image: {exc}",
            started_at=preprocess_started,
            finished_at=finished,
            preprocess_ms=_elapsed_ms(preprocess_started, finished),
        )
    preprocessed = clock()
    preprocess_ms = _elapsed_ms(preprocess_started, preprocessed)

    engine_started = preprocessed
    try:
        engine = engine_factory(settings)
    except OcrEngineUnavailable as exc:
        finished = clock()
        return _WorkerOutcome(
            error=_unavailable_message(settings, exc),
            started_at=preprocess_started,
            finished_at=finished,
            preprocess_ms=preprocess_ms,
            engine_ms=_elapsed_ms(engine_started, finished),
        )
    except Exception as exc:
        finished = clock()
        return _WorkerOutcome(
            error=f"Could not initialize OCR: {exc}",
            started_at=preprocess_started,
            finished_at=finished,
            preprocess_ms=preprocess_ms,
            engine_ms=_elapsed_ms(engine_started, finished),
        )
    engine_ready = clock()
    engine_ms = _elapsed_ms(engine_started, engine_ready)

    ocr_started = engine_ready
    try:
        raw_text = engine.recognize(prepared)
    except OcrEngineUnavailable as exc:
        finished = clock()
        return _WorkerOutcome(
            error=_unavailable_message(settings, exc),
            started_at=preprocess_started,
            finished_at=finished,
            preprocess_ms=preprocess_ms,
            engine_ms=engine_ms,
            ocr_ms=_elapsed_ms(ocr_started, finished),
        )
    except Exception as exc:
        finished = clock()
        return _WorkerOutcome(
            error=f"OCR failed: {exc}",
            started_at=preprocess_started,
            finished_at=finished,
            preprocess_ms=preprocess_ms,
            engine_ms=engine_ms,
            ocr_ms=_elapsed_ms(ocr_started, finished),
        )
    finished = clock()
    text = clean_text(raw_text or "")
    return _WorkerOutcome(
        text=text,
        started_at=preprocess_started,
        finished_at=finished,
        preprocess_ms=preprocess_ms,
        engine_ms=engine_ms,
        ocr_ms=_elapsed_ms(ocr_started, finished),
    )


class _WorkerSignals(QObject):
    finished = Signal(int, object)


class _ExtractionWorker(QRunnable):
    def __init__(
        self,
        job_id: int,
        image: Any,
        settings: Settings,
        engine_factory: EngineFactory,
        clock: Clock,
    ) -> None:
        super().__init__()
        self._job_id = job_id
        self._image = image
        self._settings = settings
        self._engine_factory = engine_factory
        self._clock = clock
        self.signals = _WorkerSignals()
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            outcome = run_worker(
                self._image,
                self._settings,
                engine_factory=self._engine_factory,
                clock=self._clock,
            )
        except Exception as exc:  # defensive: worker must always report back
            outcome = _WorkerOutcome(error=f"OCR failed: {exc}")
        self.signals.finished.emit(self._job_id, outcome)


@dataclass
class _PendingJob:
    selection: SelectionResult
    settings: Settings
    submitted_at: float
    worker: _ExtractionWorker | None = None


def _fmt_ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f}ms"


class PipelineService(QObject):
    """Runs preprocess + OCR in the thread pool and copies text to the clipboard."""

    busy_changed = Signal(bool)
    succeeded = Signal(object)  # ExtractionResult
    empty = Signal(object)  # ExtractionResult with empty text
    failed = Signal(str)

    def __init__(
        self,
        *,
        clipboard: ClipboardService | None = None,
        engine_factory: EngineFactory = build_engine,
        thread_pool: QThreadPool | None = None,
        clock: Clock = time.perf_counter,
        perf_log: PerfLog | None = None,
        perf_log_path: Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._clipboard = clipboard or ClipboardService()
        self._engine_factory = engine_factory
        self._pool = thread_pool or QThreadPool.globalInstance()
        self._clock = clock
        self._perf_log = perf_log or PerfLog(perf_log_path)
        self._next_job_id = 1
        self._jobs: dict[int, _PendingJob] = {}
        self._closed = False

    @property
    def busy(self) -> bool:
        return bool(self._jobs)

    def submit(self, selection: SelectionResult, settings: Settings) -> bool:
        """Queue one selected crop for preprocessing, OCR, and clipboard copy."""
        if self._closed:
            return False
        job_id = self._next_job_id
        self._next_job_id += 1
        job = _PendingJob(
            selection=selection,
            settings=settings,
            submitted_at=self._clock(),
        )
        worker = _ExtractionWorker(
            job_id,
            selection.image,
            settings,
            self._engine_factory,
            self._clock,
        )
        worker.signals.finished.connect(self._on_worker_finished)
        job.worker = worker
        was_busy = self.busy
        self._jobs[job_id] = job
        if not was_busy:
            self.busy_changed.emit(True)
        try:
            self._pool.start(worker)
        except Exception as exc:
            self._jobs.pop(job_id, None)
            message = f"Could not start the OCR worker: {exc}"
            logger.error("%s", message)
            if not self._jobs:
                self.busy_changed.emit(False)
            self.failed.emit(message)
            return False
        return True

    def close(self) -> None:
        """Ignore any in-flight results (used during application shutdown)."""
        self._closed = True
        was_busy = self.busy
        self._jobs.clear()
        if was_busy:
            self.busy_changed.emit(False)

    def _on_worker_finished(self, job_id: int, outcome: _WorkerOutcome) -> None:
        job = self._jobs.get(job_id)
        if job is None:
            return
        try:
            if not self._closed:
                self._complete_job(job, outcome)
        except Exception as exc:  # never leave busy stuck on an internal error
            logger.exception("unexpected pipeline failure")
            message = f"Extraction failed: {exc}"
            if not self._closed:
                self.failed.emit(message)
        finally:
            self._jobs.pop(job_id, None)
            if not self._jobs:
                self.busy_changed.emit(False)

    def _complete_job(self, job: _PendingJob, outcome: _WorkerOutcome) -> None:
        timings = ExtractionTimings(
            queue_ms=_elapsed_ms(job.submitted_at, outcome.started_at),
            preprocess_ms=outcome.preprocess_ms,
            engine_ms=outcome.engine_ms,
            ocr_ms=outcome.ocr_ms,
            hotkey_to_overlay_ms=job.selection.overlay_latency_ms,
            hotkey_to_selection_ms=_elapsed_ms(job.selection.hotkey_at, job.selection.released_at),
        )

        if outcome.error is not None:
            complete_at = self._clock()
            timings = self._finalize_timings(job, timings, complete_at)
            logger.error("extraction failed: %s", outcome.error)
            self._log_timings("error", timings, 0)
            self._record_perf(job, timings, "error", 0, error=outcome.error)
            self.failed.emit(outcome.error)
            return

        text = outcome.text or ""
        if not text.strip():
            complete_at = self._clock()
            timings = self._finalize_timings(job, timings, complete_at)
            logger.info("no text recognized in the selected region")
            self._log_timings("empty", timings, 0)
            self._record_perf(job, timings, "empty", 0)
            self.empty.emit(ExtractionResult(text="", timings=timings))
            return

        clipboard_started = self._clock()
        try:
            self._clipboard.copy_text(text, private=job.settings.private_clipboard)
        except Exception as exc:
            clipboard_finished = self._clock()
            message = f"Could not copy text to the clipboard: {exc}"
            timings = self._finalize_timings(
                job,
                replace(
                    timings,
                    clipboard_ms=_elapsed_ms(clipboard_started, clipboard_finished),
                ),
                clipboard_finished,
            )
            logger.error("%s", message)
            self._log_timings("error", timings, len(text))
            self._record_perf(job, timings, "error", len(text), error=message)
            self.failed.emit(message)
            return

        clipboard_finished = self._clock()
        timings = self._finalize_timings(
            job,
            replace(
                timings,
                clipboard_ms=_elapsed_ms(clipboard_started, clipboard_finished),
            ),
            clipboard_finished,
        )
        result = ExtractionResult(text=text, timings=timings)
        self._log_timings("ok", timings, len(text))
        self._record_perf(job, timings, "ok", len(text))
        self.succeeded.emit(result)

    def _finalize_timings(
        self, job: _PendingJob, timings: ExtractionTimings, complete_at: float
    ) -> ExtractionTimings:
        return replace(
            timings,
            selection_to_complete_ms=_elapsed_ms(job.selection.released_at, complete_at),
            hotkey_to_complete_ms=_elapsed_ms(job.selection.hotkey_at, complete_at),
        )

    def _log_timings(self, status: str, timings: ExtractionTimings, char_count: int) -> None:
        logger.info(
            "extraction %s: chars=%d, hotkey->overlay=%s, hotkey->complete=%s, "
            "selection->complete=%s, queue=%s, preprocess=%s, engine=%s, ocr=%s, clipboard=%s",
            status,
            char_count,
            _fmt_ms(timings.hotkey_to_overlay_ms),
            _fmt_ms(timings.hotkey_to_complete_ms),
            _fmt_ms(timings.selection_to_complete_ms),
            _fmt_ms(timings.queue_ms),
            _fmt_ms(timings.preprocess_ms),
            _fmt_ms(timings.engine_ms),
            _fmt_ms(timings.ocr_ms),
            _fmt_ms(timings.clipboard_ms),
        )

    def _record_perf(
        self,
        job: _PendingJob,
        timings: ExtractionTimings,
        status: str,
        char_count: int,
        *,
        error: str | None = None,
    ) -> None:
        if not job.settings.perf_log:
            return
        data: dict[str, Any] = {
            "status": status,
            "engine": job.settings.ocr_engine,
            "private_clipboard": job.settings.private_clipboard,
            "char_count": char_count,
        }
        data.update(timings.as_dict())
        if error is not None:
            data["error"] = error
        self._perf_log.record("extraction", data)


__all__ = [
    "ExtractionResult",
    "ExtractionTimings",
    "PipelineService",
    "build_engine",
    "run_worker",
]
