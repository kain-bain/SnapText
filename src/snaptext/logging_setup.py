"""Logging configuration: rotating file in ``%LOCALAPPDATA%\\SnapText\\logs``."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from snaptext import paths

ROOT_LOGGER_NAME = "snaptext"
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
MAX_BYTES = 1_000_000
BACKUP_COUNT = 3


def setup_logging(
    level: int = logging.INFO,
    log_dir: Path | None = None,
    *,
    console: bool = False,
    force: bool = False,
) -> logging.Logger:
    """Configure the ``snaptext`` logger hierarchy. Safe to call more than once.

    If the log directory cannot be created, logging degrades to a no-op rather
    than preventing the application from starting.
    """
    logger = logging.getLogger(ROOT_LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False

    if getattr(logger, "_snaptext_configured", False) and not force:
        return logger

    if force:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()

    formatter = logging.Formatter(LOG_FORMAT)
    handlers: list[logging.Handler] = []

    directory = Path(log_dir) if log_dir is not None else paths.log_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            directory / paths.LOG_FILE_NAME,
            maxBytes=MAX_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        handlers.append(file_handler)
    except OSError:
        handlers.append(logging.NullHandler())

    if console:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        handlers.append(stream_handler)

    for handler in handlers:
        logger.addHandler(handler)

    logger._snaptext_configured = True  # type: ignore[attr-defined]
    return logger
