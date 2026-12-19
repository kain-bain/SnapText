"""Text cleanup and monospace layout reconstruction.

Ported from the Phase 0 proof of concept. OCR engines (Tesseract in
particular) drop leading indentation and collapse runs of spaces; for code and
terminal captures those gaps carry meaning, so they are rebuilt from the word
boxes returned by the engine.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence

WordBox = tuple[float, float, str]  # (left_px, width_px, text)


def clean_text(text: str) -> str:
    """Drop form feeds and blank edges; keep inner line breaks and indentation."""
    lines = [ln.rstrip() for ln in text.replace("\f", "").replace("\r\n", "\n").split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def layout_lines(lines: Sequence[Sequence[WordBox]]) -> str:
    """Rebuild indentation and word gaps from word positions (monospace text).

    ``lines`` is one sequence per OCR line of ``(left_px, width_px, text)``
    tuples; an empty line marks a blank line. The character-cell width is the
    median distance between the starts of neighbouring words divided by
    (letters + one space), which is more accurate than glyph widths because it
    includes side bearings.
    """
    rows = [sorted(line, key=lambda word: word[0]) for line in lines]

    pitches = [
        (b[0] - a[0]) / (len(a[2]) + 1)
        for row in rows
        for a, b in zip(row, row[1:], strict=False)
        if len(a[2]) >= 2
    ]
    if not pitches:  # no multi-word lines: fall back to glyph widths
        pitches = [width / max(len(text), 1) for row in rows for (_, width, text) in row]
    if not pitches:
        return ""

    cell = statistics.median(pitches)
    if cell <= 0:
        return ""

    base = min(row[0][0] for row in rows if row)
    out: list[str] = []
    for row in rows:
        if not row:
            out.append("")
            continue
        text = " " * round((row[0][0] - base) / cell)
        for i, (left, _width, word) in enumerate(row):
            if i:
                prev_left, _prev_width, prev_word = row[i - 1]
                text += " " * max(1, round((left - prev_left) / cell) - len(prev_word))
            text += word
        out.append(text)
    return "\n".join(out)
