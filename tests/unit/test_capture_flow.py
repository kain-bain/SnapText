from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QObject, Signal  # noqa: E402

from snaptext.core.capture import CaptureError, CaptureFrame  # noqa: E402
from snaptext.services.capture_flow import CaptureFlow  # noqa: E402


class FakeCapture:
    def __init__(self, frame: CaptureFrame | None = None, *, error: Exception | None = None):
        self.frame = frame
        self.error = error
        self.calls = 0

    def grab_virtual_desktop(self) -> CaptureFrame:
        self.calls += 1
        if self.error is not None:
            raise self.error
        assert self.frame is not None
        return self.frame


class FakeSession(QObject):
    selected = Signal(object)
    cancelled = Signal()
    first_painted = Signal()

    def __init__(self, frame: CaptureFrame, *, start_error: Exception | None = None) -> None:
        super().__init__()
        self.frame = frame
        self.start_error = start_error
        self.started = False
        self.cancel_calls = 0
        self._finished = False

    def start(self) -> None:
        if self.start_error is not None:
            raise self.start_error
        self.started = True

    def cancel(self) -> None:
        self.cancel_calls += 1
        if not self._finished:
            self._finished = True
            self.cancelled.emit()

    def select(self, result) -> None:
        self._finished = True
        self.selected.emit(result)


class Clock:
    def __init__(self, now: float = 0.0) -> None:
        self.now = now
        self.calls = 0

    def __call__(self) -> float:
        self.calls += 1
        return self.now


def _make_flow(*, clock: Clock | None = None, **kwargs):
    frame = CaptureFrame(image=object(), origin_x=-10, origin_y=-20)  # type: ignore[arg-type]
    capture = FakeCapture(frame)
    created: list[FakeSession] = []

    def factory(f):
        session = FakeSession(f)
        created.append(session)
        return session

    flow = CaptureFlow(
        capture,  # type: ignore[arg-type]
        overlay_factory=factory,
        clock=clock or Clock(0.0),
        **kwargs,
    )
    return flow, capture, created


def test_start_emits_latency_on_first_paint_only() -> None:
    clock = Clock(100.25)
    sink: list[float] = []
    flow, capture, sessions = _make_flow(clock=clock, latency_sink=sink.append)
    emitted: list[float] = []
    flow.overlay_latency_ms.connect(emitted.append)

    assert flow.start(hotkey_at=100.0) is True
    assert capture.calls == 1
    assert len(sessions) == 1
    assert sessions[0].started is True
    assert flow.active is True

    sessions[0].first_painted.emit()
    sessions[0].first_painted.emit()

    assert flow.last_latency_ms == pytest.approx(250.0)
    assert emitted == [pytest.approx(250.0)]
    assert sink == [pytest.approx(250.0)]


def test_start_without_timestamp_uses_clock() -> None:
    values = iter([1.0, 1.1])

    def clock() -> float:
        return next(values)

    frame = CaptureFrame(image=object())  # type: ignore[arg-type]
    sessions: list[FakeSession] = []

    def factory(f):
        session = FakeSession(f)
        sessions.append(session)
        return session

    flow = CaptureFlow(
        FakeCapture(frame),  # type: ignore[arg-type]
        overlay_factory=factory,
        clock=clock,
    )
    assert flow.start() is True
    sessions[0].first_painted.emit()
    assert flow.last_latency_ms == pytest.approx(100.0)


def test_selection_is_forwarded_and_clears_active_state() -> None:
    flow, _, sessions = _make_flow()
    selected: list[object] = []
    flow.selection_made.connect(selected.append)
    assert flow.start(hotkey_at=1.0)
    result = object()
    sessions[0].select(result)

    assert selected == [result]
    assert flow.active is False
    # Stale signals after finishing are ignored.
    sessions[0].first_painted.emit()
    assert flow.last_latency_ms is None
    sessions[0].cancelled.emit()
    assert selected == [result]


def test_overlay_cancel_is_forwarded() -> None:
    flow, _, sessions = _make_flow()
    cancelled: list[bool] = []
    flow.cancelled.connect(lambda: cancelled.append(True))
    assert flow.start()
    sessions[0].cancel()
    assert cancelled == [True]
    assert flow.active is False


def test_start_is_ignored_while_selection_is_active() -> None:
    flow, capture, sessions = _make_flow()
    assert flow.start() is True
    assert flow.start() is False
    assert capture.calls == 1
    assert len(sessions) == 1


def test_capture_failure_emits_error() -> None:
    capture = FakeCapture(error=CaptureError("no display"))
    flow = CaptureFlow(capture, overlay_factory=lambda frame: FakeSession(frame))  # type: ignore[arg-type]
    errors: list[str] = []
    flow.error.connect(errors.append)
    assert flow.start() is False
    assert flow.active is False
    assert len(errors) == 1
    assert "Could not capture the screen" in errors[0]
    assert "no display" in errors[0]


def test_overlay_creation_failure_emits_error() -> None:
    frame = CaptureFrame(image=object())  # type: ignore[arg-type]
    flow = CaptureFlow(
        FakeCapture(frame),  # type: ignore[arg-type]
        overlay_factory=lambda f: (_ for _ in ()).throw(RuntimeError("no screens")),
    )
    errors: list[str] = []
    flow.error.connect(errors.append)
    assert flow.start() is False
    assert flow.active is False
    assert errors == ["Could not show the selection overlay: no screens"]


def test_overlay_start_failure_cancels_and_emits_error() -> None:
    frame = CaptureFrame(image=object())  # type: ignore[arg-type]
    session = FakeSession(frame, start_error=RuntimeError("show failed"))
    flow = CaptureFlow(
        FakeCapture(frame),  # type: ignore[arg-type]
        overlay_factory=lambda f: session,
    )
    errors: list[str] = []
    flow.error.connect(errors.append)
    assert flow.start() is False
    assert flow.active is False
    assert session.cancel_calls == 1
    assert errors == ["Could not show the selection overlay: show failed"]


def test_cancel_closes_active_session_once() -> None:
    flow, _, sessions = _make_flow()
    cancelled: list[bool] = []
    flow.cancelled.connect(lambda: cancelled.append(True))
    assert flow.start()
    flow.cancel()
    flow.cancel()
    flow.close()
    assert sessions[0].cancel_calls == 1
    assert cancelled == [True]
    assert flow.active is False
