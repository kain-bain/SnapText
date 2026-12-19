from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from snaptext.core.capture import (
    CaptureError,
    CaptureFrame,
    CaptureService,
    MonitorInfo,
    ScreenDescriptor,
    SelectionResult,
    build_screen_layouts,
    enumerate_monitors,
    local_selection_to_frame,
    source_rect_for_monitor,
)


def _fake_mss(monitors, frame_bytes, size=(2, 1), *, grab_error: bool = False):
    calls: list[dict] = []

    class FakeScreenshotter:
        def __init__(self) -> None:
            self.monitors = monitors

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def grab(self, monitor):
            calls.append(monitor)
            if grab_error:
                raise RuntimeError("desktop unavailable")
            return SimpleNamespace(
                size=SimpleNamespace(width=size[0], height=size[1]),
                bgra=frame_bytes,
            )

    module = SimpleNamespace(MSS=FakeScreenshotter, calls=calls)
    return module


def test_source_rect_handles_negative_virtual_origin() -> None:
    monitor = MonitorInfo(r"\\\\.\\DISPLAY2", left=-1920, top=-200, width=1920, height=1080)
    assert source_rect_for_monitor(monitor, (-1920, -200)) == (0, 0, 1920, 1080)
    assert source_rect_for_monitor(monitor, (0, 0)) == (-1920, -200, 1920, 1080)


def test_build_screen_layouts_pairs_screens_by_name_across_dpi() -> None:
    from PIL import Image

    monitor_primary = MonitorInfo(r"\\\\.\\DISPLAY1", 0, 0, 1920, 1080, primary=True)
    monitor_left = MonitorInfo(r"\\\\.\\DISPLAY2", -2560, -360, 2560, 1440)
    frame = CaptureFrame(Image.new("RGB", (4480, 1440)), origin_x=-2560, origin_y=-360)
    screens = [
        ScreenDescriptor(r"\\\\.\\DISPLAY1", -2048, -288, 1536, 864),  # 125%
        ScreenDescriptor(r"\\\\.\\DISPLAY2", 0, 0, 1280, 720),  # 200%
    ]

    layouts = build_screen_layouts(frame, [monitor_primary, monitor_left], screens)

    assert [layout.screen.name for layout in layouts] == [
        r"\\\\.\\DISPLAY1",
        r"\\\\.\\DISPLAY2",
    ]
    assert layouts[0].monitor is monitor_primary
    assert layouts[0].source_rect == (2560, 360, 1920, 1080)
    assert layouts[1].monitor is monitor_left
    assert layouts[1].source_rect == (0, 0, 2560, 1440)


def test_build_screen_layouts_rejects_missing_monitor() -> None:
    from PIL import Image

    frame = CaptureFrame(Image.new("RGB", (1920, 1080)))
    screen = ScreenDescriptor(r"\\\\.\\DISPLAY9", 0, 0, 1920, 1080)
    with pytest.raises(CaptureError, match="no physical monitor"):
        build_screen_layouts(frame, [], [screen])


def test_build_screen_layouts_rejects_monitor_outside_frame() -> None:
    from PIL import Image

    frame = CaptureFrame(Image.new("RGB", (1920, 1080)))
    monitor = MonitorInfo(r"\\\\.\\DISPLAY1", 100, 0, 1920, 1080)
    screen = ScreenDescriptor(r"\\\\.\\DISPLAY1", 0, 0, 1920, 1080)
    with pytest.raises(CaptureError, match="outside"):
        build_screen_layouts(frame, [monitor], [screen])


@pytest.mark.parametrize(
    ("ratio", "logical", "expected"),
    [
        (1.0, (1920, 1080), (10, 20, 100, 200)),
        (1.25, (1536, 864), (13, 25, 125, 250)),
        (1.5, (1280, 720), (15, 30, 150, 300)),
        (1.75, (1097, 617), (18, 35, 175, 350)),
        (2.0, (960, 540), (20, 40, 200, 400)),
    ],
)
def test_local_selection_maps_logical_drag_to_physical_pixels(ratio, logical, expected) -> None:
    logical_w, logical_h = logical
    source_rect = (0, 0, int(round(logical_w * ratio)), int(round(logical_h * ratio)))
    x0 = expected[0] * logical_w / source_rect[2]
    y0 = expected[1] * logical_h / source_rect[3]
    x1 = (expected[0] + expected[2]) * logical_w / source_rect[2]
    y1 = (expected[1] + expected[3]) * logical_h / source_rect[3]

    actual = local_selection_to_frame(
        x0,
        y0,
        x1,
        y1,
        logical_size=logical,
        source_rect=source_rect,
    )
    assert actual == pytest.approx(expected, abs=1)


def test_local_selection_maps_negative_origin_and_offset_source() -> None:
    # Screen is physically 1920x1080 at virtual origin (-1920, -100), shown at 150%.
    rect = local_selection_to_frame(
        100,
        50,
        300,
        250,
        logical_size=(1280, 720),
        source_rect=(-1920, -100, 1920, 1080),
    )
    assert rect == (-1920 + 150, -100 + 75, 300, 300)


def test_local_selection_clamps_to_screen_and_normalizes_reverse_drag() -> None:
    rect = local_selection_to_frame(
        1100,
        800,
        -200,
        -50,
        logical_size=(1000, 500),
        source_rect=(100, 200, 2000, 1000),
    )
    assert rect == (100, 200, 2000, 1000)


def test_local_selection_returns_empty_for_degenerate_drag() -> None:
    assert local_selection_to_frame(
        10, 10, 10, 40, logical_size=(100, 100), source_rect=(5, 6, 200, 200)
    ) == (25, 26, 0, 0)
    assert local_selection_to_frame(
        10, 10, 40, 10, logical_size=(0, 100), source_rect=(5, 6, 200, 200)
    ) == (5, 6, 0, 0)


def test_capture_frame_crop_and_selection_result_rect() -> None:
    from PIL import Image

    image = Image.new("RGB", (20, 10), (1, 2, 3))
    frame = CaptureFrame(image=image, origin_x=-20, origin_y=-5)
    assert frame.origin == (-20, -5)
    assert frame.size == (20, 10)
    assert frame.crop((2, 3, 4, 5)).size == (4, 5)
    result = SelectionResult(image=image, x=1, y=2, width=3, height=4)
    assert result.rect == (1, 2, 3, 4)


def test_capture_service_converts_bgra_and_returns_origin() -> None:
    frame_bytes = bytes([30, 20, 10, 0, 60, 50, 40, 0])
    monitors = [{"left": -1920, "top": -200, "width": 2, "height": 1}]
    module = _fake_mss(monitors, frame_bytes)

    frame = CaptureService(module).grab_virtual_desktop()

    assert module.calls == [monitors[0]]
    assert frame.origin == (-1920, -200)
    assert frame.image.mode == "RGB"
    assert frame.image.size == (2, 1)
    assert frame.image.getpixel((0, 0)) == (10, 20, 30)
    assert frame.image.getpixel((1, 0)) == (40, 50, 60)


def test_capture_service_reports_missing_monitors() -> None:
    module = _fake_mss([], b"")
    with pytest.raises(CaptureError, match="no monitors"):
        CaptureService(module).grab_virtual_desktop()


def test_capture_service_wraps_grab_failure() -> None:
    module = _fake_mss([{"left": 0, "top": 0, "width": 2, "height": 1}], b"", grab_error=True)
    with pytest.raises(CaptureError, match="could not capture"):
        CaptureService(module).grab_virtual_desktop()


def test_capture_service_supports_legacy_mss_entry_point() -> None:
    frame_bytes = bytes([1, 2, 3, 0, 4, 5, 6, 0])
    monitors = [{"left": 0, "top": 0, "width": 2, "height": 1}]

    class Legacy:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def grab(self, monitor):
            return SimpleNamespace(
                size=SimpleNamespace(width=2, height=1),
                bgra=frame_bytes,
            )

    legacy = Legacy()
    legacy.monitors = monitors
    module = SimpleNamespace(mss=lambda: legacy)
    frame = CaptureService(module).grab_virtual_desktop()
    assert frame.image.getpixel((1, 0)) == (6, 5, 4)


def test_capture_service_reports_module_without_entry_point() -> None:
    with pytest.raises(CaptureError, match="does not expose"):
        CaptureService(SimpleNamespace(monitors=[])).grab_virtual_desktop()


@pytest.mark.skipif(sys.platform == "win32", reason="non-Windows guard")
def test_enumerate_monitors_requires_windows() -> None:
    with pytest.raises(CaptureError, match="only supported on Windows"):
        enumerate_monitors()


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 monitor enumeration")
def test_enumerate_monitors_returns_real_monitors() -> None:
    monitors = enumerate_monitors()
    assert monitors
    assert all(m.width > 0 and m.height > 0 and m.name for m in monitors)
    assert sum(1 for m in monitors if m.primary) == 1
