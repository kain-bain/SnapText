from __future__ import annotations

from snaptext.core.layout import clean_text, layout_lines


def test_clean_text_strips_edges_and_forms_feeds() -> None:
    raw = "\x0c\n\n  first  \n\n  second\r\n\n\n"
    assert clean_text(raw) == "  first\n\n  second"


def test_clean_text_handles_empty_and_whitespace() -> None:
    assert clean_text("") == ""
    assert clean_text(" \n\t\n") == ""


def test_layout_lines_rebuilds_indentation_and_word_gap() -> None:
    rows = [
        [(0, 30, "def"), (40, 20, "foo")],
        [(20, 10, "x")],
    ]
    assert layout_lines(rows) == "def foo\n  x"


def test_layout_lines_preserves_blank_rows() -> None:
    rows = [
        [(0, 10, "a")],
        [],
        [(0, 10, "b")],
    ]
    assert layout_lines(rows) == "a\n\nb"


def test_layout_lines_preserves_wide_runs() -> None:
    rows = [
        [(0, 20, "ab"), (30, 20, "cd"), (60, 20, "ef")],
        [(0, 20, "ab"), (50, 20, "cd")],
    ]
    assert layout_lines(rows) == "ab cd ef\nab   cd"


def test_layout_lines_unordered_words_are_sorted_by_position() -> None:
    rows = [[(40, 20, "foo"), (0, 30, "def")]]
    assert layout_lines(rows) == "def foo"


def test_layout_lines_empty_input() -> None:
    assert layout_lines([]) == ""
    assert layout_lines([[], []]) == ""


def test_layout_lines_zero_cell_does_not_divide_by_zero() -> None:
    assert layout_lines([[(0, 0, "ab"), (0, 0, "cd")]]) == ""
