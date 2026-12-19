"""OCR engine factory and exports."""

from __future__ import annotations

from typing import Any

from snaptext.core.ocr.base import OcrEngine, OcrEngineUnavailable
from snaptext.core.ocr.tesseract import TesseractEngine
from snaptext.core.ocr.windows import WindowsOcrEngine

ENGINE_NAMES = ("windows", "tesseract")
_ENGINES: dict[str, type[OcrEngine]] = {
    "windows": WindowsOcrEngine,
    "tesseract": TesseractEngine,
}


def create_engine(name: str = "windows", **kwargs: Any) -> OcrEngine:
    """Create an engine by name.

    Raises ``ValueError`` for an unknown name and ``OcrEngineUnavailable`` when
    the engine cannot be loaded on this machine.
    """
    try:
        engine_cls = _ENGINES[name]
    except KeyError:
        raise ValueError(f"unknown OCR engine {name!r}; expected one of {ENGINE_NAMES}") from None
    return engine_cls(**kwargs)


__all__ = [
    "ENGINE_NAMES",
    "OcrEngine",
    "OcrEngineUnavailable",
    "TesseractEngine",
    "WindowsOcrEngine",
    "create_engine",
]
