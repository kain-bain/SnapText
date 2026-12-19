from __future__ import annotations

import sys

import pytest

from snaptext.core.clipboard import (
    CF_UNICODETEXT,
    PRIVATE_CLIPBOARD_FORMATS,
    ClipboardError,
    ClipboardService,
    _unicode_payload,
    copy_text_win32,
)


def test_unicode_payload_is_utf16le_with_nul() -> None:
    assert _unicode_payload("A") == b"A\x00\x00\x00"
    assert _unicode_payload("hi").decode("utf-16-le") == "hi\0"


def test_private_format_names() -> None:
    assert CF_UNICODETEXT == 13
    assert PRIVATE_CLIPBOARD_FORMATS == (
        "ExcludeClipboardContentFromMonitorProcessing",
        "CanIncludeInClipboardHistory",
        "CanUploadToCloudClipboard",
    )


@pytest.mark.skipif(sys.platform == "win32", reason="only verifies non-Windows guard")
def test_win32_copy_unavailable_off_windows() -> None:
    with pytest.raises(ClipboardError):
        copy_text_win32("hello")


@pytest.mark.skipif(sys.platform == "win32", reason="only verifies non-Windows guard")
def test_service_private_copy_unavailable_off_windows() -> None:
    with pytest.raises(ClipboardError):
        ClipboardService().copy_text("hello", private=True)


@pytest.mark.skipif(sys.platform == "win32", reason="only verifies missing-Qt behavior")
def test_service_normal_copy_requires_qt_on_linux() -> None:
    with pytest.raises(ClipboardError):
        ClipboardService().copy_text("hello")
