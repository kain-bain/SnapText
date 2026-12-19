"""Windows-only integration tests: real OCR engines on a rendered image."""

from __future__ import annotations

import sys

import pytest
from PIL import Image, ImageDraw, ImageFont

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows engines only")

from snaptext.core.ocr import OcrEngineUnavailable, create_engine  # noqa: E402


def render_text(text: str = "HELLO SNAPTEXT") -> Image.Image:
    img = Image.new("RGB", (1100, 260), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 72)
    draw.text((40, 70), text, fill="black", font=font)
    return img


def test_windows_ocr_reads_rendered_text() -> None:
    try:
        engine = create_engine("windows", lang_tag="en-US")
    except OcrEngineUnavailable as exc:
        pytest.skip(f"Windows OCR unavailable: {exc}")
    text = engine.recognize(render_text())
    assert "HELLO" in text.upper()
    assert "SNAPTEXT" in text.upper()


def test_windows_ocr_keep_layout_returns_text() -> None:
    try:
        engine = create_engine("windows", lang_tag="en-US", keep_layout=True)
    except OcrEngineUnavailable as exc:
        pytest.skip(f"Windows OCR unavailable: {exc}")
    text = engine.recognize(render_text("CODE LINE"))
    assert "CODE" in text.upper()


def test_tesseract_reads_rendered_text() -> None:
    try:
        engine = create_engine(
            "tesseract",
            lang="eng",
            cmd=r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        )
    except OcrEngineUnavailable as exc:
        pytest.skip(f"Tesseract unavailable: {exc}")
    text = engine.recognize(render_text())
    assert "HELLO" in text.upper()
