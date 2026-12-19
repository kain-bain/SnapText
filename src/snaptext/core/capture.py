"""Virtual-desktop capture, monitor geometry, and selection coordinate mapping.

Coordinates:
- ``CaptureFrame`` is a frozen screenshot of the whole virtual desktop in
  physical pixels; ``origin_x/origin_y`` is its top-left in Windows virtual
  desktop coordinates (which may be negative when monitors are left of or
  above the primary one).
- ``MonitorInfo`` rectangles are physical pixels in that same desktop space.
- ``ScreenDescriptor`` rectangles are Qt's device-independent pixels.
- Selections are mapped from an overlay's logical widget coordinates into
  frame pixel coordinates using the actual physical/logical size ratio.
"""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from PIL import Image


class CaptureError(RuntimeError):
    """Raised when the screen cannot be captured or mapped."""


@dataclass(frozen=True)
class CaptureFrame:
    """One frozen screenshot of the full virtual desktop (physical pixels)."""

    image: Image.Image
    origin_x: int = 0
    origin_y: int = 0

    @property
    def origin(self) -> tuple[int, int]:
        return (self.origin_x, self.origin_y)

    @property
    def size(self) -> tuple[int, int]:
        return self.image.size

    def crop(self, rect: tuple[int, int, int, int]) -> Image.Image:
        x, y, width, height = rect
        return self.image.crop((x, y, x + width, y + height))


@dataclass(frozen=True)
class MonitorInfo:
    """A physical monitor rectangle in Windows virtual-desktop pixels."""

    name: str
    left: int
    top: int
    width: int
    height: int
    primary: bool = False

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.width, self.height)


@dataclass(frozen=True)
class ScreenDescriptor:
    """A Qt screen's name and logical (device-independent) geometry."""

    name: str
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class ScreenLayout:
    """Maps one overlay window to its region inside a :class:`CaptureFrame`."""

    screen: ScreenDescriptor
    monitor: MonitorInfo
    source_rect: tuple[int, int, int, int]  # x, y, width, height in frame pixels


@dataclass(frozen=True)
class SelectionResult:
    """A cropped selection in frame pixel coordinates."""

    image: Image.Image
    x: int
    y: int
    width: int
    height: int
    hotkey_at: float | None = None
    released_at: float | None = None
    overlay_latency_ms: float | None = None

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return (self.x, self.y, self.width, self.height)


def source_rect_for_monitor(
    monitor: MonitorInfo, frame_origin: tuple[int, int]
) -> tuple[int, int, int, int]:
    """Return ``monitor`` as ``(x, y, width, height)`` inside the frame."""
    return (
        monitor.left - frame_origin[0],
        monitor.top - frame_origin[1],
        monitor.width,
        monitor.height,
    )


def build_screen_layouts(
    frame: CaptureFrame,
    monitors: Sequence[MonitorInfo],
    screens: Sequence[ScreenDescriptor],
) -> tuple[ScreenLayout, ...]:
    """Pair each Qt screen with its physical monitor region in ``frame``."""
    if not screens:
        raise CaptureError("no screens available")
    by_name = {monitor.name: monitor for monitor in monitors}
    frame_width, frame_height = frame.size
    layouts: list[ScreenLayout] = []

    for screen in screens:
        if screen.width <= 0 or screen.height <= 0:
            raise CaptureError(f"screen {screen.name!r} has empty logical geometry")
        monitor = by_name.get(screen.name)
        if monitor is None:
            raise CaptureError(f"no physical monitor found for screen {screen.name!r}")
        if monitor.width <= 0 or monitor.height <= 0:
            raise CaptureError(f"monitor {monitor.name!r} has empty geometry")
        source = source_rect_for_monitor(monitor, frame.origin)
        sx, sy, sw, sh = source
        if sx < 0 or sy < 0 or sx + sw > frame_width or sy + sh > frame_height:
            raise CaptureError(
                f"monitor {monitor.name!r} lies outside the captured virtual desktop"
            )
        layouts.append(ScreenLayout(screen=screen, monitor=monitor, source_rect=source))

    return tuple(layouts)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def local_selection_to_frame(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    logical_size: tuple[int, int],
    source_rect: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    """Map a drag in overlay logical pixels to clamped frame pixel coordinates.

    The overlay draws ``source_rect`` stretched over ``logical_size``; using
    that same ratio keeps the crop aligned with what the user saw, including
    fractional Windows DPI scaling (125%, 150%, 175%, 200%).
    """
    logical_width, logical_height = logical_size
    source_x, source_y, source_width, source_height = source_rect
    if logical_width <= 0 or logical_height <= 0 or source_width <= 0 or source_height <= 0:
        return (source_x, source_y, 0, 0)

    left_local, right_local = sorted(
        (_clamp(x0, 0.0, float(logical_width)), _clamp(x1, 0.0, float(logical_width)))
    )
    top_local, bottom_local = sorted(
        (_clamp(y0, 0.0, float(logical_height)), _clamp(y1, 0.0, float(logical_height)))
    )

    def scale_x(value: float) -> int:
        return max(0, min(source_width, int(round(value * source_width / logical_width))))

    def scale_y(value: float) -> int:
        return max(0, min(source_height, int(round(value * source_height / logical_height))))

    left = scale_x(left_local)
    right = scale_x(right_local)
    top = scale_y(top_local)
    bottom = scale_y(bottom_local)
    if right <= left or bottom <= top:
        return (source_x + left, source_y + top, 0, 0)
    return (source_x + left, source_y + top, right - left, bottom - top)


def ensure_dpi_awareness() -> None:
    """Opt into per-monitor DPI awareness on Windows (idempotent, best effort).

    Qt does this for its own process when creating the GUI application, but
    Win32 monitor enumeration and ``mss`` captures must agree on physical
    pixels even when called before Qt initializes.
    """
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_context = getattr(user32, "SetProcessDpiAwarenessContext", None)
        if set_context is not None:
            set_context.argtypes = [ctypes.c_void_p]
            set_context.restype = ctypes.c_int
            # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 == -4
            if set_context(ctypes.c_void_p(-4)):
                return
    except Exception:
        pass
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetProcessDPIAware()
    except Exception:
        pass


def enumerate_monitors() -> tuple[MonitorInfo, ...]:
    """Enumerate physical monitors using Win32 (DPI-aware physical pixels)."""
    if sys.platform != "win32":
        raise CaptureError("monitor enumeration is only supported on Windows")
    ensure_dpi_awareness()
    from ctypes import wintypes

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    enum_proc_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )
    user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        enum_proc_type,
        wintypes.LPARAM,
    ]
    user32.EnumDisplayMonitors.restype = wintypes.BOOL

    found: list[MonitorInfo] = []

    def callback(
        monitor_handle: Any,
        _hdc: Any,
        _rect: Any,
        _lparam: Any,
    ) -> bool:
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if not user32.GetMonitorInfoW(monitor_handle, ctypes.byref(info)):
            return True
        rect = info.rcMonitor
        found.append(
            MonitorInfo(
                name=str(info.szDevice),
                left=int(rect.left),
                top=int(rect.top),
                width=int(rect.right - rect.left),
                height=int(rect.bottom - rect.top),
                primary=bool(info.dwFlags & 1),
            )
        )
        return True

    callback_ref = enum_proc_type(callback)
    ok = user32.EnumDisplayMonitors(None, None, callback_ref, 0)
    if not found:
        if not ok:
            raise CaptureError("EnumDisplayMonitors failed")
        raise CaptureError("no monitors found")
    if not ok:
        raise CaptureError("EnumDisplayMonitors failed")
    return tuple(found)


class CaptureService:
    """Grabs the full virtual desktop once per invocation using ``mss``."""

    def __init__(self, mss_module: Any | None = None) -> None:
        self._mss_module = mss_module

    def grab_virtual_desktop(self) -> CaptureFrame:
        module = self._mss_module
        if module is None:
            try:
                import mss as module  # type: ignore[no-redef]
            except Exception as exc:  # mss may be absent or fail to load
                raise CaptureError(f"mss is not available: {exc}") from exc

        try:
            with _open_mss(module) as screenshotter:
                monitors = screenshotter.monitors
                if not monitors:
                    raise CaptureError("mss reported no monitors")
                monitor = monitors[0]
                raw = screenshotter.grab(monitor)
                raw_size = raw.size
                if hasattr(raw_size, "width") and hasattr(raw_size, "height"):
                    size = (int(raw_size.width), int(raw_size.height))
                else:
                    size = (int(raw_size[0]), int(raw_size[1]))
                image = Image.frombytes("RGB", size, raw.bgra, "raw", "BGRX")
        except CaptureError:
            raise
        except Exception as exc:
            raise CaptureError(f"could not capture the screen: {exc}") from exc

        return CaptureFrame(
            image=image,
            origin_x=int(monitor["left"]),
            origin_y=int(monitor["top"]),
        )


def _open_mss(module: Any) -> Any:
    """Open an mss context, supporting both old and new mss entry points."""
    factory = getattr(module, "MSS", None) or getattr(module, "mss", None)
    if factory is None:
        raise CaptureError("installed mss module does not expose MSS/mss")
    return factory()
