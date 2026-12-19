"""OCR engine interface: image in, text out."""

from __future__ import annotations

from abc import ABC, abstractmethod

from PIL import Image


class OcrEngineUnavailable(RuntimeError):
    """Raised when an engine cannot be created (not installed, wrong OS, no language)."""


class OcrEngine(ABC):
    """The seam every OCR backend implements."""

    name = "base"

    @abstractmethod
    def recognize(self, img: Image.Image) -> str:
        """Return the recognized text for ``img``."""
        raise NotImplementedError
