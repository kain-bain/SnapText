"""Per-screen selection overlay windows for a frozen desktop frame."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from PIL import Image
from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication, QWidget

from snaptext.core.capture import (
    CaptureError,
    CaptureFrame,
    MonitorInfo,
    ScreenDescriptor,
    ScreenLayout,
    SelectionResult,
    build_screen_layouts,
    enumerate_monitors,
    local_selection_to_frame,
)

logger = logging.getLogger(__name__)

MIN_SELECTION_PX = 4
_ACCENT = QColor("#4DA3FF")
_DIM_COLOR = QColor(0, 0, 0, 120)


class OverlayError(RuntimeError):
    """Raised when overlay windows cannot be created."""


def _pil_to_qpixmap(image: Image.Image) -> QPixmap:
    rgb = image if image.mode == "RGB" else image.convert("RGB")
    width, height = rgb.size
    # Format_RGB32 is 0xffRRGGBB in native little-endian order, i.e. BGRX
    # bytes, which mss already provides and Pillow can emit directly.
    data = rgb.tobytes("raw", "BGRX")
    qimage = QImage(
        data,
        width,
        height,
        width * 4,
        QImage.Format.Format_RGB32,
    )
    return QPixmap.fromImage(qimage)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _screen_descriptors_from_qt() -> list[ScreenDescriptor]:
    if QGuiApplication.instance() is None:
        raise OverlayError("a Qt GUI application must exist to read screens")
    descriptors: list[ScreenDescriptor] = []
    for screen in QGuiApplication.screens():
        geometry = screen.geometry()
        descriptors.append(
            ScreenDescriptor(
                name=screen.name(),
                x=geometry.x(),
                y=geometry.y(),
                width=geometry.width(),
                height=geometry.height(),
            )
        )
    if not descriptors:
        raise OverlayError("no screens available")
    return descriptors


class SelectionOverlay(QWidget):
    """One frameless, topmost window covering a single screen."""

    region_selected = Signal(object)  # tuple: x, y, width, height in frame pixels
    cancelled = Signal()
    first_painted = Signal()

    def __init__(self, layout: ScreenLayout, frame_pixmap: QPixmap) -> None:
        window_flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        super().__init__(None, window_flags)
        self.layout = layout
        self._logical_size = (layout.screen.width, layout.screen.height)
        self._source_rect_tuple = layout.source_rect
        self._source_rect = QRect(*layout.source_rect)
        self._frame_pixmap = frame_pixmap

        self._origin: QPointF | None = None
        self._current: QPointF | None = None
        self._dragging = False
        self._painted_once = False

        self.setGeometry(
            layout.screen.x,
            layout.screen.y,
            layout.screen.width,
            layout.screen.height,
        )
        self.setWindowTitle("SnapText Selection")
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _clamp_point(self, point: QPointF) -> QPointF:
        return QPointF(
            _clamp(float(point.x()), 0.0, float(self.width())),
            _clamp(float(point.y()), 0.0, float(self.height())),
        )

    def _local_bounds(self) -> tuple[float, float, float, float] | None:
        if self._origin is None or self._current is None:
            return None
        x0, x1 = sorted((float(self._origin.x()), float(self._current.x())))
        y0, y1 = sorted((float(self._origin.y()), float(self._current.y())))
        return (x0, y0, x1, y1)

    def _source_qrect_for_bounds(self, bounds: tuple[float, float, float, float]) -> QRectF:
        x0, y0, x1, y1 = bounds
        sx, sy, sw, sh = self._source_rect_tuple
        lw, lh = self._logical_size
        return QRectF(
            sx + x0 * sw / lw,
            sy + y0 * sh / lh,
            (x1 - x0) * sw / lw,
            (y1 - y0) * sh / lh,
        )

    def _reset_drag(self) -> None:
        self._origin = None
        self._current = None
        self._dragging = False

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()
            self.cancelled.emit()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = self._clamp_point(event.position())
            self._current = self._origin
            self._dragging = True
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._current = self._clamp_point(event.position())
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._dragging:
            super().mouseReleaseEvent(event)
            return

        self._current = self._clamp_point(event.position())
        bounds = self._local_bounds()
        self._reset_drag()
        if bounds is None:
            self.update()
            event.accept()
            return

        x0, y0, x1, y1 = bounds
        rect = local_selection_to_frame(
            x0,
            y0,
            x1,
            y1,
            logical_size=self._logical_size,
            source_rect=self._source_rect_tuple,
        )
        if rect[2] >= MIN_SELECTION_PX and rect[3] >= MIN_SELECTION_PX:
            event.accept()
            self.region_selected.emit(rect)
            return

        # Tiny click/drag: ignore it and keep the overlay open for another try.
        self.update()
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            event.accept()
            self.cancelled.emit()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        target = self.rect()
        painter.drawPixmap(target, self._frame_pixmap, self._source_rect)
        painter.fillRect(target, _DIM_COLOR)

        bounds = self._local_bounds() if self._dragging else None
        if bounds is not None:
            x0, y0, x1, y1 = bounds
            if x1 > x0 and y1 > y0:
                selection_rect = QRectF(QPointF(x0, y0), QPointF(x1, y1))
                source = self._source_qrect_for_bounds(bounds)
                painter.setClipRect(selection_rect)
                painter.drawPixmap(selection_rect, self._frame_pixmap, source)
                painter.setClipping(False)

                pen = QPen(_ACCENT)
                pen.setWidth(2)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(selection_rect)
                self._draw_size_label(painter, bounds)
        painter.end()
        if not self._painted_once:
            self._painted_once = True
            self.first_painted.emit()

    def _draw_size_label(
        self, painter: QPainter, bounds: tuple[float, float, float, float]
    ) -> None:
        x0, y0, x1, y1 = bounds
        frame_rect = local_selection_to_frame(
            x0,
            y0,
            x1,
            y1,
            logical_size=self._logical_size,
            source_rect=self._source_rect_tuple,
        )
        label = f"{frame_rect[2]} \u00d7 {frame_rect[3]}"

        font = self.font()
        font.setPointSize(max(9, font.pointSize()))
        painter.setFont(font)
        metrics = painter.fontMetrics()
        padding = 5.0
        width = metrics.horizontalAdvance(label) + 2 * padding
        height = metrics.height() + 2 * padding
        left = min(
            max(x0 + 8.0, 4.0),
            max(4.0, float(self.width()) - width - 4.0),
        )
        top = min(
            max(y0 + 8.0, 4.0),
            max(4.0, float(self.height()) - height - 4.0),
        )
        label_rect = QRectF(left, top, width, height)
        painter.fillRect(label_rect, QColor(0, 0, 0, 190))
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, label)


class OverlaySession(QObject):
    """Shows one selection overlay per screen and reports the chosen crop."""

    selected = Signal(object)  # SelectionResult
    cancelled = Signal()
    first_painted = Signal()

    def __init__(
        self,
        frame: CaptureFrame,
        monitors: Sequence[MonitorInfo] | None = None,
        screens: Sequence[ScreenDescriptor] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._frame = frame
        try:
            monitor_list = list(monitors) if monitors is not None else list(enumerate_monitors())
            screen_list = list(screens) if screens is not None else _screen_descriptors_from_qt()
            layouts = build_screen_layouts(frame, monitor_list, screen_list)
            self._pixmap = _pil_to_qpixmap(frame.image)
        except OverlayError:
            raise
        except (CaptureError, Exception) as exc:
            raise OverlayError(str(exc)) from exc

        self._overlays: list[SelectionOverlay] = []
        for layout in layouts:
            overlay = SelectionOverlay(layout, self._pixmap)
            overlay.region_selected.connect(self._on_region_selected)
            overlay.cancelled.connect(self._on_cancelled)
            overlay.first_painted.connect(self._on_first_painted)
            self._overlays.append(overlay)

        self._finished = False
        self._first_painted_emitted = False
        self._event_filter_installed = False

    @property
    def overlays(self) -> tuple[SelectionOverlay, ...]:
        return tuple(self._overlays)

    @property
    def active(self) -> bool:
        return not self._finished

    def start(self) -> None:
        """Show every screen's overlay simultaneously and focus one."""
        if self._finished or not self._overlays:
            return
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            self._event_filter_installed = True

        for overlay in self._overlays:
            overlay.show()
            overlay.raise_()

        target = self._overlay_at_cursor() or self._overlays[0]
        target.raise_()
        target.activateWindow()
        target.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def _overlay_at_cursor(self) -> SelectionOverlay | None:
        cursor_pos = QCursor.pos()
        for overlay in self._overlays:
            if overlay.frameGeometry().contains(cursor_pos):
                return overlay
        return None

    def cancel(self) -> None:
        if self._finished:
            return
        self._finish()
        self.cancelled.emit()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if self._finished:
            return False
        if event.type() == QEvent.Type.KeyPress:
            if isinstance(event, QKeyEvent) and event.key() == Qt.Key.Key_Escape:
                self.cancel()
                return True
        if event.type() == QEvent.Type.MouseButtonPress:
            if isinstance(event, QMouseEvent) and event.button() == Qt.MouseButton.RightButton:
                self.cancel()
                return True
        return False

    def _on_region_selected(self, rect: tuple[int, int, int, int]) -> None:
        if self._finished:
            return
        x, y, width, height = (int(value) for value in rect)
        selection = SelectionResult(
            image=self._frame.crop((x, y, width, height)),
            x=x,
            y=y,
            width=width,
            height=height,
        )
        self._finish()
        self.selected.emit(selection)

    def _on_cancelled(self) -> None:
        if self._finished:
            return
        self._finish()
        self.cancelled.emit()

    def _on_first_painted(self) -> None:
        if self._finished or self._first_painted_emitted:
            return
        self._first_painted_emitted = True
        self.first_painted.emit()

    def _finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        if self._event_filter_installed:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            self._event_filter_installed = False

        overlays = self._overlays
        self._overlays = []
        for overlay in overlays:
            overlay.hide()
            overlay.close()
            overlay.deleteLater()
