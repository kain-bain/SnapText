from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("PySide6")

from PIL import Image  # noqa: E402
from PySide6.QtCore import QThreadPool  # noqa: E402

from snaptext.config import Settings  # noqa: E402
from snaptext.core.capture import SelectionResult  # noqa: E402
from snaptext.core.ocr import OcrEngineUnavailable  # noqa: E402
from snaptext.services import pipeline as pipeline_module  # noqa: E402
from snaptext.services.pipeline import (  # noqa: E402
    ExtractionResult,
    PipelineService,
    build_engine,
    run_worker,
)


class FakeEngine:
    name = "fake"

    def __init__(
        self,
        text: str = "hello",
        *,
        recognize_error: Exception | None = None,
        delay: float = 0.0,
        started: threading.Event | None = None,
        gate: threading.Event | None = None,
        finished: threading.Event | None = None,
    ) -> None:
        self.text = text
        self.recognize_error = recognize_error
        self.delay = delay
        self.started = started
        self.gate = gate
        self.finished = finished
        self.recognize_calls = 0
        self.images: list[Any] = []
        self.thread_ids: list[int] = []

    def recognize(self, img: Image.Image) -> str:
        self.recognize_calls += 1
        self.images.append(img)
        self.thread_ids.append(threading.get_ident())
        if self.started is not None:
            self.started.set()
        if self.gate is not None:
            assert self.gate.wait(5.0), "gate was never released"
        if self.delay:
            time.sleep(self.delay)
        try:
            if self.recognize_error is not None:
                raise self.recognize_error
            return self.text
        finally:
            if self.finished is not None:
                self.finished.set()


class FakeClipboard:
    def __init__(self, *, error: Exception | None = None, delay: float = 0.0) -> None:
        self.error = error
        self.delay = delay
        self.calls: list[tuple[str, bool]] = []

    def copy_text(self, text: str, private: bool = False) -> None:
        if self.delay:
            time.sleep(self.delay)
        self.calls.append((text, private))
        if self.error is not None:
            raise self.error


def _image() -> Image.Image:
    img = Image.new("RGB", (120, 40), "white")
    img.putpixel((10, 10), (0, 0, 0))
    return img


def _selection(
    image: Any = None,
    *,
    hotkey_at: float | None = None,
    released_at: float | None = None,
    overlay_latency_ms: float | None = None,
) -> SelectionResult:
    return SelectionResult(
        image=_image() if image is None else image,
        x=0,
        y=0,
        width=120,
        height=40,
        hotkey_at=hotkey_at,
        released_at=released_at,
        overlay_latency_ms=overlay_latency_ms,
    )


def _wait_for(qt_app: Any, predicate: Callable[[], bool], timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qt_app.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    qt_app.processEvents()
    return bool(predicate())


def _drain(qt_app: Any, duration: float = 0.05) -> None:
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        qt_app.processEvents()
        time.sleep(0.005)


def _make_service(
    engine: FakeEngine | None = None,
    *,
    clipboard: FakeClipboard | None = None,
    pool: Any = None,
    perf_log_path: Path | None = None,
    engine_factory: Any = None,
) -> tuple[PipelineService, list[ExtractionResult], list[str], list[ExtractionResult], list[bool]]:
    succeeded: list[ExtractionResult] = []
    failed: list[str] = []
    empty: list[ExtractionResult] = []
    busy: list[bool] = []

    def default_factory(_settings: Settings) -> FakeEngine:
        assert engine is not None
        return engine

    service = PipelineService(
        clipboard=clipboard or FakeClipboard(),
        engine_factory=engine_factory or default_factory,
        thread_pool=pool if pool is not None else QThreadPool(),
        perf_log_path=perf_log_path,
    )
    service.succeeded.connect(succeeded.append)
    service.failed.connect(failed.append)
    service.empty.connect(empty.append)
    service.busy_changed.connect(busy.append)
    return service, succeeded, failed, empty, busy


def test_submit_runs_preprocess_and_ocr_on_worker_then_copies_text(qt_app) -> None:
    main_thread = threading.get_ident()
    engine = FakeEngine(text="Hello world  ")
    clipboard = FakeClipboard()
    service, succeeded, failed, empty, busy = _make_service(engine, clipboard=clipboard)

    now = time.perf_counter()
    selection = _selection(
        hotkey_at=now - 0.1,
        released_at=now - 0.05,
        overlay_latency_ms=125.0,
    )
    assert service.submit(selection, Settings()) is True
    assert _wait_for(qt_app, lambda: bool(succeeded))

    assert failed == []
    assert empty == []
    assert busy == [True, False]
    assert service.busy is False
    result = succeeded[0]
    assert result.text == "Hello world"
    assert result.empty is False
    assert result.timings.queue_ms is not None and result.timings.queue_ms >= 0
    assert result.timings.preprocess_ms is not None and result.timings.preprocess_ms >= 0
    assert result.timings.engine_ms is not None and result.timings.engine_ms >= 0
    assert result.timings.ocr_ms is not None and result.timings.ocr_ms >= 0
    assert result.timings.clipboard_ms is not None and result.timings.clipboard_ms >= 0
    assert result.timings.hotkey_to_overlay_ms == pytest.approx(125.0)
    assert result.timings.hotkey_to_selection_ms == pytest.approx(50.0, abs=5.0)
    assert result.timings.selection_to_complete_ms is not None
    assert result.timings.selection_to_complete_ms >= 50.0
    assert result.timings.hotkey_to_complete_ms is not None
    assert result.timings.hotkey_to_complete_ms >= 100.0
    assert clipboard.calls == [("Hello world", False)]
    assert engine.recognize_calls == 1
    assert engine.thread_ids and engine.thread_ids[0] != main_thread
    assert engine.images[0].size != (0, 0)


def test_empty_result_is_distinct_and_clipboard_untouched(qt_app) -> None:
    engine = FakeEngine(text=" \n\t\n ")
    clipboard = FakeClipboard()
    service, succeeded, failed, empty, busy = _make_service(engine, clipboard=clipboard)

    service.submit(_selection(), Settings())
    assert _wait_for(qt_app, lambda: bool(empty))

    assert succeeded == []
    assert failed == []
    assert busy == [True, False]
    assert clipboard.calls == []
    result = empty[0]
    assert result.text == ""
    assert result.empty is True
    assert result.timings.ocr_ms is not None


def test_private_clipboard_setting_is_forwarded(qt_app) -> None:
    engine = FakeEngine(text="secret")
    clipboard = FakeClipboard()
    service, succeeded, _, _, _ = _make_service(engine, clipboard=clipboard)

    service.submit(_selection(), Settings(private_clipboard=True))
    assert _wait_for(qt_app, lambda: bool(succeeded))
    assert clipboard.calls == [("secret", True)]


def test_worker_uses_configured_settings_and_clean_text(qt_app) -> None:
    seen: list[Settings] = []

    def factory(settings: Settings) -> FakeEngine:
        seen.append(settings)
        return FakeEngine(text="\nLine one  \r\nLine two\n\n")

    service, succeeded, _, _, _ = _make_service(engine_factory=factory)
    settings = Settings(ocr_engine="tesseract", preprocess_variant="raw", private_clipboard=False)
    service.submit(_selection(), settings)
    assert _wait_for(qt_app, lambda: bool(succeeded))

    assert seen == [settings]
    assert succeeded[0].text == "Line one\nLine two"


def test_timings_track_selection_and_hotkey_offsets(qt_app) -> None:
    engine = FakeEngine(text="abc", delay=0.03)
    clipboard = FakeClipboard(delay=0.01)
    service, succeeded, _, _, _ = _make_service(engine, clipboard=clipboard)

    now = time.perf_counter()
    selection = _selection(
        hotkey_at=now - 0.5,
        released_at=now - 0.2,
        overlay_latency_ms=137.5,
    )
    service.submit(selection, Settings())
    assert _wait_for(qt_app, lambda: bool(succeeded))

    timings = succeeded[0].timings
    assert timings.hotkey_to_overlay_ms == pytest.approx(137.5)
    assert timings.hotkey_to_selection_ms == pytest.approx(300.0, abs=5.0)
    assert timings.ocr_ms is not None and timings.ocr_ms >= 25.0
    assert timings.clipboard_ms is not None and timings.clipboard_ms >= 8.0
    assert timings.selection_to_complete_ms is not None
    assert timings.selection_to_complete_ms >= 200.0
    assert timings.hotkey_to_complete_ms is not None
    assert timings.hotkey_to_complete_ms == pytest.approx(
        timings.selection_to_complete_ms + timings.hotkey_to_selection_ms, abs=0.01
    )


def test_missing_windows_language_pack_reports_clear_message(qt_app) -> None:
    def factory(_settings: Settings) -> FakeEngine:
        raise OcrEngineUnavailable("language pack not installed")

    service, succeeded, failed, empty, busy = _make_service(engine_factory=factory)
    settings = Settings(ocr_engine="windows", ocr_language="fr-FR")
    assert service.submit(_selection(), settings) is True
    assert _wait_for(qt_app, lambda: bool(failed))

    assert succeeded == [] and empty == []
    assert busy == [True, False]
    message = failed[0]
    assert "Windows OCR is unavailable" in message
    assert "fr-FR" in message
    assert "language pack" in message
    assert "Settings" in message


def test_missing_tesseract_reports_clear_message(qt_app) -> None:
    def factory(_settings: Settings) -> FakeEngine:
        raise OcrEngineUnavailable("tesseract not found")

    service, succeeded, failed, empty, _ = _make_service(engine_factory=factory)
    settings = Settings(ocr_engine="tesseract", tesseract_lang="deu")
    service.submit(_selection(), settings)
    assert _wait_for(qt_app, lambda: bool(failed))

    assert succeeded == [] and empty == []
    message = failed[0]
    assert "Tesseract OCR is unavailable" in message
    assert "tesseract not found" in message
    assert "Tesseract path" in message
    assert "deu" in message


def test_unavailable_engine_during_recognize_uses_same_message(qt_app) -> None:
    engine = FakeEngine(recognize_error=OcrEngineUnavailable("pack disappeared"))
    service, succeeded, failed, empty, _ = _make_service(engine)
    settings = Settings(ocr_engine="windows", ocr_language="en-US")
    service.submit(_selection(), settings)
    assert _wait_for(qt_app, lambda: bool(failed))

    assert succeeded == [] and empty == []
    message = failed[0]
    assert "Windows OCR is unavailable" in message
    assert "en-US" in message
    assert "pack disappeared" in message


def test_ocr_failure_reports_message_and_leaves_clipboard_alone(qt_app) -> None:
    engine = FakeEngine(recognize_error=RuntimeError("boom"))
    clipboard = FakeClipboard()
    service, succeeded, failed, empty, busy = _make_service(engine, clipboard=clipboard)
    service.submit(_selection(), Settings())
    assert _wait_for(qt_app, lambda: bool(failed))

    assert succeeded == [] and empty == []
    assert clipboard.calls == []
    assert failed == ["OCR failed: boom"]
    assert busy == [True, False]


def test_engine_init_failure_reports_message(qt_app) -> None:
    def factory(_settings: Settings) -> FakeEngine:
        raise RuntimeError("init boom")

    service, _, failed, _, _ = _make_service(engine_factory=factory)
    service.submit(_selection(), Settings())
    assert _wait_for(qt_app, lambda: bool(failed))
    assert failed == ["Could not initialize OCR: init boom"]


def test_preprocess_failure_reports_message(qt_app) -> None:
    engine = FakeEngine(text="unused")
    service, succeeded, failed, empty, _ = _make_service(engine)
    service.submit(_selection(image="not an image"), Settings())
    assert _wait_for(qt_app, lambda: bool(failed))

    assert succeeded == [] and empty == []
    assert failed and failed[0].startswith("Could not process the captured image:")


def test_clipboard_failure_reports_message(qt_app) -> None:
    engine = FakeEngine(text="copy me")
    clipboard = FakeClipboard(error=RuntimeError("denied"))
    service, succeeded, failed, empty, busy = _make_service(engine, clipboard=clipboard)
    service.submit(_selection(), Settings())
    assert _wait_for(qt_app, lambda: bool(failed))

    assert succeeded == [] and empty == []
    assert clipboard.calls == [("copy me", False)]
    assert failed == ["Could not copy text to the clipboard: denied"]
    assert busy == [True, False]


def test_submit_returns_while_ocr_is_running_and_busy_stays_true(qt_app) -> None:
    started = threading.Event()
    gate = threading.Event()
    finished = threading.Event()
    engine = FakeEngine(text="slow", started=started, gate=gate, finished=finished)
    service, succeeded, _, _, busy = _make_service(engine)

    started_at = time.monotonic()
    assert service.submit(_selection(), Settings()) is True
    assert time.monotonic() - started_at < 0.2
    assert service.busy is True
    assert busy == [True]
    assert started.wait(3.0)

    # Event loop remains responsive while the worker is blocked.
    qt_app.processEvents()
    assert service.busy is True
    assert succeeded == []

    gate.set()
    assert finished.wait(3.0)
    assert _wait_for(qt_app, lambda: bool(succeeded))
    assert service.busy is False
    assert busy == [True, False]


def test_multiple_jobs_share_one_busy_window(qt_app) -> None:
    pool = QThreadPool()
    pool.setMaxThreadCount(1)
    engine = FakeEngine(text="multi", delay=0.01)
    service, succeeded, failed, empty, busy = _make_service(engine, pool=pool)

    assert service.submit(_selection(), Settings()) is True
    assert service.submit(_selection(), Settings()) is True
    assert _wait_for(qt_app, lambda: len(succeeded) == 2)

    assert failed == [] and empty == []
    assert busy == [True, False]
    assert service.busy is False
    assert [result.text for result in succeeded] == ["multi", "multi"]


def test_pool_start_failure_reports_error_and_clears_busy(qt_app) -> None:
    class FailingPool:
        def start(self, _worker: Any) -> None:
            raise RuntimeError("pool dead")

    service, succeeded, failed, empty, busy = _make_service(FakeEngine(), pool=FailingPool())

    assert service.submit(_selection(), Settings()) is False
    assert succeeded == [] and empty == []
    assert failed == ["Could not start the OCR worker: pool dead"]
    assert busy == [True, False]
    assert service.busy is False


def test_close_ignores_in_flight_result_and_subsequent_submits(qt_app) -> None:
    started = threading.Event()
    gate = threading.Event()
    finished = threading.Event()
    engine = FakeEngine(text="late", started=started, gate=gate, finished=finished)
    service, succeeded, failed, empty, busy = _make_service(engine)

    assert service.submit(_selection(), Settings()) is True
    assert started.wait(3.0)
    service.close()
    assert service.busy is False
    assert busy == [True, False]
    assert service.submit(_selection(), Settings()) is False

    gate.set()
    assert finished.wait(3.0)
    _drain(qt_app, 0.1)

    assert succeeded == [] and failed == [] and empty == []
    assert busy == [True, False]


def test_perf_log_records_success_when_enabled(qt_app, tmp_path: Path) -> None:
    path = tmp_path / "perf.jsonl"
    engine = FakeEngine(text="timed")
    service, succeeded, _, _, _ = _make_service(engine, perf_log_path=path)

    now = time.perf_counter()
    selection = _selection(
        hotkey_at=now - 0.3,
        released_at=now - 0.1,
        overlay_latency_ms=120.0,
    )
    service.submit(selection, Settings(perf_log=True))
    assert _wait_for(qt_app, lambda: bool(succeeded))

    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert data["event"] == "extraction"
    assert data["status"] == "ok"
    assert data["engine"] == "windows"
    assert data["private_clipboard"] is False
    assert data["char_count"] == 5
    for key in (
        "queue_ms",
        "preprocess_ms",
        "engine_ms",
        "ocr_ms",
        "clipboard_ms",
        "hotkey_to_overlay_ms",
        "hotkey_to_selection_ms",
        "selection_to_complete_ms",
        "hotkey_to_complete_ms",
    ):
        assert isinstance(data[key], (int, float)) and data[key] >= 0
    assert "error" not in data


def test_perf_log_is_written_for_empty_and_failed_when_enabled(qt_app, tmp_path: Path) -> None:
    path = tmp_path / "perf.jsonl"

    empty_service, _, _, empty, _ = _make_service(FakeEngine(text="  "), perf_log_path=path)
    empty_service.submit(_selection(), Settings(perf_log=True))
    assert _wait_for(qt_app, lambda: bool(empty))

    failing_service, _, failed, _, _ = _make_service(
        FakeEngine(recognize_error=RuntimeError("nope")), perf_log_path=path
    )
    failing_service.submit(_selection(), Settings(perf_log=True))
    assert _wait_for(qt_app, lambda: bool(failed))

    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [entry["status"] for entry in entries] == ["empty", "error"]
    assert entries[1]["error"] == "OCR failed: nope"
    assert entries[1]["char_count"] == 0


def test_perf_log_is_not_written_when_disabled(qt_app, tmp_path: Path) -> None:
    path = tmp_path / "perf.jsonl"
    service, succeeded, _, _, _ = _make_service(FakeEngine(text="abc"), perf_log_path=path)
    service.submit(_selection(), Settings(perf_log=False))
    assert _wait_for(qt_app, lambda: bool(succeeded))
    assert not path.exists()


def test_timings_are_logged_at_info_level(qt_app, caplog: pytest.LogCaptureFixture) -> None:
    service, succeeded, _, _, _ = _make_service(FakeEngine(text="logged"))
    now = time.perf_counter()
    selection = _selection(hotkey_at=now - 0.1, released_at=now - 0.05, overlay_latency_ms=120.0)
    with caplog.at_level("INFO", logger="snaptext.services.pipeline"):
        service.submit(selection, Settings())
        assert _wait_for(qt_app, lambda: bool(succeeded))

    text = caplog.text
    assert "extraction ok: chars=6" in text
    assert "hotkey->overlay=120.0ms" in text
    assert "hotkey->complete=" in text
    assert "preprocess=" in text and "ocr=" in text and "clipboard=" in text


def test_build_engine_passes_settings_to_windows_engine(monkeypatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_create(name: str, **kwargs: Any) -> object:
        calls.append((name, kwargs))
        return object()

    monkeypatch.setattr(pipeline_module, "create_engine", fake_create)
    settings = Settings(
        ocr_engine="windows",
        ocr_language="de-DE",
        keep_layout=True,
    )
    build_engine(settings)
    assert calls == [
        (
            "windows",
            {"lang_tag": "de-DE", "keep_layout": True},
        )
    ]


def test_build_engine_passes_settings_to_tesseract_engine(monkeypatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_create(name: str, **kwargs: Any) -> object:
        calls.append((name, kwargs))
        return object()

    monkeypatch.setattr(pipeline_module, "create_engine", fake_create)
    settings = Settings(
        ocr_engine="tesseract",
        tesseract_lang="fra",
        tesseract_psm=4,
        tesseract_cmd=r"C:\Tools\tesseract.exe",
        keep_layout=True,
    )
    build_engine(settings)
    assert calls == [
        (
            "tesseract",
            {
                "lang": "fra",
                "psm": 4,
                "cmd": r"C:\Tools\tesseract.exe",
                "keep_layout": True,
            },
        )
    ]


def test_build_engine_rejects_unknown_engine() -> None:
    with pytest.raises(ValueError, match="unknown OCR engine"):
        build_engine(Settings(ocr_engine="magic"))


def test_run_worker_returns_error_outcome_without_raising() -> None:
    outcome = run_worker("not an image", Settings())
    assert outcome.text is None
    assert outcome.error is not None
    assert outcome.error.startswith("Could not process the captured image:")
    assert outcome.preprocess_ms is not None
