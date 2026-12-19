"""Tesseract OCR backend (optional "Code mode" engine)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from PIL import Image

from snaptext.core.layout import clean_text, layout_lines
from snaptext.core.ocr.base import OcrEngine, OcrEngineUnavailable

DEFAULT_TESSERACT_CANDIDATES = (
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
)


def rows_from_tesseract_data(data: Mapping[str, Sequence[Any]]) -> list[list[tuple[int, int, str]]]:
    """Convert ``pytesseract.image_to_data`` output into layout rows.

    Keeps only word-level entries with a non-negative confidence. A blank row
    is inserted between lines and an extra blank row between paragraphs/blocks.
    """
    rows: list[list[tuple[int, int, str]]] = []
    current_key: tuple[int, int, int] | None = None
    last_par: tuple[int, int] | None = None

    for i, text in enumerate(data["text"]):
        if data["level"][i] != 5 or not str(text).strip() or float(data["conf"][i]) < 0:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        par = key[:2]
        if key != current_key:
            if last_par is not None and par != last_par:
                rows.append([])  # blank line between paragraphs / blocks
            rows.append([])
            current_key, last_par = key, par
        rows[-1].append((data["left"][i], data["width"][i], str(text)))
    return rows


class TesseractEngine(OcrEngine):
    name = "tesseract"

    def __init__(
        self,
        lang: str = "eng",
        psm: int = 6,
        cmd: str | None = None,
        keep_layout: bool = False,
    ) -> None:
        try:
            import pytesseract
        except Exception as exc:  # missing optional dependency
            raise OcrEngineUnavailable(f"pytesseract is not available: {exc}") from exc

        if cmd:
            pytesseract.pytesseract.tesseract_cmd = cmd
        else:
            for candidate in DEFAULT_TESSERACT_CANDIDATES:
                if candidate.exists():
                    pytesseract.pytesseract.tesseract_cmd = str(candidate)
                    break

        try:
            pytesseract.get_tesseract_version()  # raises if the binary is missing
        except Exception as exc:
            raise OcrEngineUnavailable(f"Tesseract binary not found: {exc}") from exc

        self._pt = pytesseract
        self.lang = lang
        self.psm = psm
        self.keep_layout = keep_layout
        self.config = f"--oem 1 --psm {psm} -c preserve_interword_spaces=1"

    def recognize(self, img: Image.Image) -> str:
        if not self.keep_layout:
            return clean_text(self._pt.image_to_string(img, lang=self.lang, config=self.config))

        # Tesseract drops leading indentation, so rebuild it from word boxes.
        data = self._pt.image_to_data(
            img,
            lang=self.lang,
            config=self.config,
            output_type=self._pt.Output.DICT,
        )
        return clean_text(layout_lines(rows_from_tesseract_data(data)))
