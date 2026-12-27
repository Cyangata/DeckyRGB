"""Bounded rotating file logger preventing disk bloat on 64 GB Steam Decks."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

MAX_LOG_BYTES = 1_048_576  # 1 MiB
BACKUP_COUNT = 1  # Total ceiling ~2 MiB


def configure_file_logging(logger: logging.Logger, log_dir: Path) -> logging.Logger:
    """Attach a bounded rotating file handler idempotently."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "deckyrgb.log"

    for handler in logger.handlers:
        if isinstance(handler, RotatingFileHandler) and Path(handler.baseFilename) == log_file:
            return logger

    file_handler = RotatingFileHandler(
        filename=str(log_file),
        maxBytes=MAX_LOG_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.setLevel(logging.INFO)
    return logger
