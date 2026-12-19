from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from snaptext.services.perf import PerfLog


def test_record_writes_json_lines_with_timestamp_and_rounding(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "perf.jsonl"
    perf = PerfLog(path)

    assert perf.path == path
    perf.record(
        "extraction",
        {
            "status": "ok",
            "count": 7,
            "ratio": 12.3456,
            "private": True,
            "missing": None,
            "engine": "windows",
            "other": object(),
        },
    )
    perf.record("extraction", {"status": "empty"})

    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["event"] == "extraction"
    assert first["status"] == "ok"
    assert first["count"] == 7
    assert first["ratio"] == 12.35
    assert first["private"] is True
    assert first["missing"] is None
    assert first["engine"] == "windows"
    assert isinstance(first["other"], str)
    assert "timestamp" in first and "T" in first["timestamp"]
    assert json.loads(lines[1])["status"] == "empty"


def test_write_failure_is_logged_not_raised(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    target = tmp_path / "dir-as-file"
    target.mkdir()
    perf = PerfLog(target)

    with caplog.at_level(logging.WARNING, logger="snaptext.services.perf"):
        perf.record("extraction", {"status": "ok"})

    assert any("could not write performance log" in record.message for record in caplog.records)


def test_default_path_uses_paths_helper(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from snaptext import paths

    monkeypatch.setenv("SNAPTEXT_DATA_DIR", str(tmp_path / "data"))
    assert PerfLog().path == tmp_path / "data" / "perf.jsonl"
    assert paths.perf_log_file() == tmp_path / "data" / "perf.jsonl"
