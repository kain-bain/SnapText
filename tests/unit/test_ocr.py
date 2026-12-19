from __future__ import annotations

import sys

import pytest

from snaptext.core.layout import layout_lines
from snaptext.core.ocr import ENGINE_NAMES, OcrEngine, OcrEngineUnavailable, create_engine
from snaptext.core.ocr.tesseract import rows_from_tesseract_data


def make_tess_data() -> dict[str, list]:
    return {
        "level": [1, 4, 5, 5, 5, 5, 5, 5],
        "page_num": [1, 1, 1, 1, 1, 1, 1, 1],
        "block_num": [1, 1, 1, 1, 1, 1, 2, 2],
        "par_num": [1, 1, 1, 1, 1, 2, 1, 1],
        "line_num": [1, 1, 1, 1, 2, 1, 1, 1],
        "word_num": [0, 0, 1, 2, 1, 1, 1, 2],
        "left": [0, 0, 0, 40, 20, 0, 0, 40],
        "top": [0, 0, 0, 0, 20, 40, 60, 60],
        "width": [500, 500, 30, 30, 20, 30, 20, 20],
        "height": [100, 100, 20, 20, 20, 20, 20, 20],
        "conf": [-1, -1, 95, 90, 88, -1, 80, 85],
        "text": ["", "", "foo", "bar", "baz", "", "qux", "quux"],
    }


def test_engine_names_are_locked() -> None:
    assert ENGINE_NAMES == ("windows", "tesseract")


def test_unknown_engine_raises_value_error() -> None:
    with pytest.raises(ValueError):
        create_engine("magic")


def test_abstract_engine_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        OcrEngine()  # type: ignore[abstract]


@pytest.mark.skipif(sys.platform == "win32", reason="only verifies non-Windows guard")
def test_windows_engine_unavailable_off_windows() -> None:
    with pytest.raises(OcrEngineUnavailable):
        create_engine("windows")


def test_rows_structure() -> None:
    rows = rows_from_tesseract_data(make_tess_data())
    # line 1, then line 2 (same paragraph), then a blank paragraph separator + new line.
    assert rows[0] == [(0, 30, "foo"), (40, 30, "bar")]
    assert rows[1] == [(20, 20, "baz")]
    assert rows[2] == []
    assert rows[3] == [(0, 20, "qux"), (40, 20, "quux")]


def test_layout_of_collected_rows() -> None:
    rows = rows_from_tesseract_data(make_tess_data())
    text = layout_lines(rows)
    assert "foo bar" in text
    assert "  baz" in text
    assert "qux quux" in text
    assert "\n\n" in text
