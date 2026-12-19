"""Windows-only integration test: selection → worker pipeline → clipboard."""

from __future__ import annotations

import sys
import threading
import time

import pytest

pytest.importorskip("PySide6")

from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from PySide6.QtCore import QThreadPool  # noqa: E402

from snaptext.config import Settings  # noqa: E402
from snaptext.core.capture import SelectionResult  # noqa: E402
from snaptext.services.pipeline import ExtractionResult, PipelineService  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows OCR only")


class RecordingClipboard:
    def __init__(self) -> None:
        self.calls: list[tuple[str, bool, int]] = []

    def copy_text(self, text: str, private: bool = False) -> None:
        self.calls.append((text, private, threading.get_ident()))


def _render_text(text: str) -> Image.Image:
    img = Image.new("RGB", (1100, 260), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 72)
    draw.text((40, 70), text, fill="black", font=font)
    return img


def _wait_for(qt_app, predicate, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qt_app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qt_app.processEvents()
    return bool(predicate())


def test_windows_ocr_pipeline_end_to_end(qt_app) -> None:
    clipboard = RecordingClipboard()
    succeeded: list[ExtractionResult] = []
    failed: list[str] = []
    busy: list[bool] = []

    service = PipelineService(
        clipboard=clipboard,  # type: ignore[arg-type]
        thread_pool=QThreadPool(),
    )
    service.succeeded.connect(succeeded.append)
    service.failed.connect(failed.append)
    service.busy_changed.connect(busy.append)

    image = _render_text("HELLO SNAPTEXT")
    now = time.perf_counter()
    selection = SelectionResult(
        image=image,
        x=0,
        y=0,
        width=image.width,
        height=image.height,
        hotkey_at=now - 0.5,
        released_at=now - 0.1,
        overlay_latency_ms=140.0,
    )
    settings = Settings(
        ocr_engine="windows",
        ocr_language="en-US",
        preprocess_variant="basic",
        private_clipboard=True,
    )

    assert service.submit(selection, settings) is True
    assert _wait_for(qt_app, lambda: bool(succeeded or failed))

    if failed:
        if "unavailable" in failed[0]:
            pytest.skip(f"Windows OCR unavailable: {failed[0]}")
        pytest.fail(f"pipeline failed: {failed[0]}")

    result = succeeded[0]
    assert "HELLO" in result.text.upper()
    assert "SNAPTEXT" in result.text.upper()
    assert busy == [True, False]
    assert len(clipboard.calls) == 1
    assert clipboard.calls[0][0] == result.text
    assert clipboard.calls[0][1] is True
    assert clipboard.calls[0][2] == threading.get_ident()  # clipboard on GUI thread

    timings = result.timings
    assert timings.hotkey_to_overlay_ms == pytest.approx(140.0)
    assert timings.hotkey_to_selection_ms is not None
    assert timings.hotkey_to_complete_ms is not None
    assert timings.hotkey_to_complete_ms >= timings.hotkey_to_selection_ms
    assert timings.ocr_ms is not None and timings.ocr_ms > 0
    assert timings.preprocess_ms is not None and timings.preprocess_ms >= 0
