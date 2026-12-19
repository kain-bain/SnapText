from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PIL import Image  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from snaptext.core.capture import (  # noqa: E402
    CaptureFrame,
    MonitorInfo,
    ScreenDescriptor,
    SelectionResult,
)
from snaptext.ui.overlay import (  # noqa: E402
    MIN_SELECTION_PX,
    OverlayError,
    OverlaySession,
)


def _quadrant_image(width: int = 400, height: int = 300) -> Image.Image:
    image = Image.new("RGB", (width, height), (255, 255, 255))
    pixels = image.load()
    assert pixels is not None
    for y in range(height):
        for x in range(width):
            if x < width // 2 and y < height // 2:
                pixels[x, y] = (255, 255, 255)
            elif x >= width // 2 and y < height // 2:
                pixels[x, y] = (255, 0, 0)
            elif x < width // 2 and y >= height // 2:
                pixels[x, y] = (0, 255, 0)
            else:
                pixels[x, y] = (0, 0, 255)
    return image


def _frame(width: int = 400, height: int = 300, ox: int = 0, oy: int = 0) -> CaptureFrame:
    return CaptureFrame(_quadrant_image(width, height), origin_x=ox, origin_y=oy)


def _single_screen_setup(
    *,
    logical_size: tuple[int, int] | None = None,
    origin: tuple[int, int] = (0, 0),
    frame_size: tuple[int, int] = (400, 300),
) -> tuple[CaptureFrame, list[MonitorInfo], list[ScreenDescriptor]]:
    frame_w, frame_h = frame_size
    lw, lh = logical_size or (frame_w, frame_h)
    ox, oy = origin
    frame = CaptureFrame(_quadrant_image(frame_w, frame_h), origin_x=ox, origin_y=oy)
    monitor = MonitorInfo(r"\\\\.\\DISPLAY1", ox, oy, frame_w, frame_h, primary=True)
    screen = ScreenDescriptor(r"\\\\.\\DISPLAY1", 0, 0, lw, lh)
    return frame, [monitor], [screen]


def _drag(overlay, start: QPoint, end: QPoint) -> None:
    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(overlay, end)
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=end)


def _wait_painted(qt_app, session: OverlaySession) -> None:
    for _ in range(5):
        qt_app.processEvents()
    for overlay in session.overlays:
        overlay.repaint()
    qt_app.processEvents()


def test_session_creates_one_overlay_per_screen_showing_all(qt_app) -> None:
    frame = _frame(400, 300)
    monitors = [
        MonitorInfo(r"\\\\.\\DISPLAY1", 0, 0, 200, 300, primary=True),
        MonitorInfo(r"\\\\.\\DISPLAY2", 200, 0, 200, 300),
    ]
    screens = [
        ScreenDescriptor(r"\\\\.\\DISPLAY1", 0, 0, 160, 240),
        ScreenDescriptor(r"\\\\.\\DISPLAY2", 160, 0, 100, 150),
    ]
    session = OverlaySession(frame, monitors=monitors, screens=screens)
    painted: list[bool] = []
    session.first_painted.connect(lambda: painted.append(True))
    try:
        assert len(session.overlays) == 2
        first, second = session.overlays
        assert first.geometry().getRect() == (0, 0, 160, 240)
        assert second.geometry().getRect() == (160, 0, 100, 150)
        for overlay in session.overlays:
            flags = overlay.windowFlags()
            assert flags & Qt.WindowType.FramelessWindowHint
            assert flags & Qt.WindowType.WindowStaysOnTopHint
            assert overlay.cursor().shape() == Qt.CursorShape.CrossCursor

        session.start()
        qt_app.processEvents()
        assert first.isVisible()
        assert second.isVisible()

        _wait_painted(qt_app, session)
        assert painted == [True]
        for overlay in session.overlays:
            overlay.repaint()
        qt_app.processEvents()
        assert painted == [True]
        assert session.active is True
    finally:
        session.cancel()
    assert session.active is False
    assert session.overlays == ()


def test_selection_maps_logical_drag_to_physical_crop(qt_app) -> None:
    frame, monitors, screens = _single_screen_setup(logical_size=(200, 150), frame_size=(400, 300))
    session = OverlaySession(frame, monitors=monitors, screens=screens)
    selected: list[SelectionResult] = []
    session.selected.connect(selected.append)
    try:
        session.start()
        qt_app.processEvents()
        overlay = session.overlays[0]
        _drag(overlay, QPoint(10, 20), QPoint(60, 80))
        qt_app.processEvents()
    finally:
        session.cancel()

    assert len(selected) == 1
    result = selected[0]
    assert result.rect == (20, 40, 100, 120)
    assert result.image.size == (100, 120)
    assert result.image.getpixel((0, 0)) == frame.image.getpixel((20, 40))
    assert result.image.getpixel((20, 20)) == frame.image.getpixel((40, 60))
    assert result.image.getpixel((80, 80)) == frame.image.getpixel((100, 100))
    assert session.active is False


def test_selection_uses_monitor_source_offset(qt_app) -> None:
    frame = _frame(400, 300)
    monitors = [
        MonitorInfo(r"\\\\.\\DISPLAY1", 0, 0, 200, 300, primary=True),
        MonitorInfo(r"\\\\.\\DISPLAY2", 200, 0, 200, 300),
    ]
    screens = [
        ScreenDescriptor(r"\\\\.\\DISPLAY1", 0, 0, 200, 300),
        ScreenDescriptor(r"\\\\.\\DISPLAY2", 200, 0, 100, 150),
    ]
    session = OverlaySession(frame, monitors=monitors, screens=screens)
    selected: list[SelectionResult] = []
    session.selected.connect(selected.append)
    try:
        session.start()
        qt_app.processEvents()
        _drag(session.overlays[1], QPoint(10, 10), QPoint(30, 20))
        qt_app.processEvents()
    finally:
        session.cancel()

    assert len(selected) == 1
    result = selected[0]
    assert result.rect == (220, 20, 40, 20)
    assert result.image.getpixel((0, 0)) == frame.image.getpixel((220, 20))


def test_drag_is_clamped_to_the_screen_it_started_on(qt_app) -> None:
    frame, monitors, screens = _single_screen_setup(logical_size=(100, 75), frame_size=(200, 150))
    session = OverlaySession(frame, monitors=monitors, screens=screens)
    selected: list[SelectionResult] = []
    session.selected.connect(selected.append)
    try:
        session.start()
        qt_app.processEvents()
        overlay = session.overlays[0]
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
        outside = QMouseEvent(
            QMouseEvent.Type.MouseMove,
            QPointF(-50, -40),
            QPointF(-50, -40),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(overlay, outside)
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(-50, -40))
        qt_app.processEvents()
    finally:
        session.cancel()

    assert len(selected) == 1
    assert selected[0].rect == (0, 0, 20, 20)


def test_minimum_selection_size_is_ignored_and_overlay_stays_open(qt_app) -> None:
    frame, monitors, screens = _single_screen_setup()
    session = OverlaySession(frame, monitors=monitors, screens=screens)
    selected: list[SelectionResult] = []
    session.selected.connect(selected.append)
    try:
        session.start()
        qt_app.processEvents()
        overlay = session.overlays[0]
        # Maps to a 3x3 physical selection, under MIN_SELECTION_PX.
        _drag(overlay, QPoint(10, 10), QPoint(12, 12))
        qt_app.processEvents()
        assert selected == []
        assert session.active is True
        assert overlay.isVisible()

        _drag(overlay, QPoint(10, 10), QPoint(10 + MIN_SELECTION_PX, 10 + MIN_SELECTION_PX))
        qt_app.processEvents()
    finally:
        session.cancel()

    assert len(selected) == 1
    assert selected[0].rect[2:] == (MIN_SELECTION_PX, MIN_SELECTION_PX)


def test_escape_cancels_active_selection(qt_app) -> None:
    frame, monitors, screens = _single_screen_setup()
    session = OverlaySession(frame, monitors=monitors, screens=screens)
    cancelled: list[bool] = []
    session.cancelled.connect(lambda: cancelled.append(True))
    session.start()
    qt_app.processEvents()
    overlay = session.overlays[0]
    QTest.keyClick(overlay, Qt.Key.Key_Escape)
    qt_app.processEvents()
    assert cancelled == [True]
    assert session.active is False
    session.cancel()
    assert cancelled == [True]


def test_right_click_cancels_active_selection(qt_app) -> None:
    frame, monitors, screens = _single_screen_setup()
    session = OverlaySession(frame, monitors=monitors, screens=screens)
    cancelled: list[bool] = []
    session.cancelled.connect(lambda: cancelled.append(True))
    session.start()
    qt_app.processEvents()
    overlay = session.overlays[0]
    QTest.mouseClick(overlay, Qt.MouseButton.RightButton, pos=QPoint(20, 20))
    qt_app.processEvents()
    assert cancelled == [True]
    assert session.active is False


def test_paint_dims_frame_and_keeps_selection_bright(qt_app) -> None:
    frame, monitors, screens = _single_screen_setup()
    session = OverlaySession(frame, monitors=monitors, screens=screens)
    try:
        session.start()
        qt_app.processEvents()
        overlay = session.overlays[0]
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
        QTest.mouseMove(overlay, QPoint(120, 100))
        qt_app.processEvents()

        pixmap = overlay.grab()
        image = pixmap.toImage()
        dpr = pixmap.devicePixelRatio()

        def sample(x: int, y: int):
            return image.pixelColor(int(round(x * dpr)), int(round(y * dpr)))

        dimmed = sample(5, 5)
        inside = sample(70, 60)
        assert 100 <= dimmed.red() <= 160
        assert inside.red() == 255 and inside.green() == 255 and inside.blue() == 255
        # The selection border uses the accent color.
        border = sample(20, 20)
        assert border.blue() > border.red()
        # The size label darkens a patch near the selection's top-left corner.
        label = sample(35, 32)
        assert label.red() < 100
    finally:
        session.cancel()


def test_overlay_rejects_invalid_setup(qt_app) -> None:
    frame = _frame(100, 100)
    with pytest.raises(OverlayError):
        OverlaySession(frame, monitors=[], screens=[])
    monitor = MonitorInfo(r"\\\\.\\MISSING", 0, 0, 100, 100)
    screen = ScreenDescriptor(r"\\\\.\\DISPLAY1", 0, 0, 100, 100)
    with pytest.raises(OverlayError, match="no physical monitor"):
        OverlaySession(frame, monitors=[monitor], screens=[screen])
