from __future__ import annotations

import logging
from pathlib import Path

import pytest

from snaptext.logging_setup import ROOT_LOGGER_NAME, setup_logging


@pytest.fixture
def clean_logger():
    yield
    logger = logging.getLogger(ROOT_LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    if hasattr(logger, "_snaptext_configured"):
        delattr(logger, "_snaptext_configured")


def test_writes_to_rotating_file(tmp_path: Path, clean_logger) -> None:
    logger = setup_logging(log_dir=tmp_path, force=True)
    logger.info("hello snaptext")
    for handler in logger.handlers:
        handler.flush()
    content = (tmp_path / "snaptext.log").read_text(encoding="utf-8")
    assert "hello snaptext" in content
    assert "INFO" in content


def test_repeated_setup_does_not_duplicate_handlers(tmp_path: Path, clean_logger) -> None:
    first = setup_logging(log_dir=tmp_path, force=True)
    count = len(first.handlers)
    second = setup_logging(log_dir=tmp_path, force=False)
    assert second is first
    assert len(second.handlers) == count


def test_unusable_log_dir_degrades_to_null_handler(tmp_path: Path, clean_logger) -> None:
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")
    logger = setup_logging(log_dir=blocker / "logs", force=True)
    assert logger.handlers
    assert isinstance(logger.handlers[0], logging.NullHandler)
    logger.info("does not raise")
