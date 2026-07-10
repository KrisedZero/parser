"""Logging configuration.

Sets up a structured, rotating file logger plus a console handler.  The file
handler always captures ``DEBUG`` and above; the console handler honours the
configured ``LOG_LEVEL``.
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

_LOGS_DIR = Path(__file__).resolve().parent / "logs"
_LOG_FILE = _LOGS_DIR / "tgposter.log"

_FORMAT = "%(asctime)s %(levelname)-8s [%(name)s] %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

logger = logging.getLogger("tgposter")


def setup_logging(level: str = "INFO", max_bytes: int = 10 * 1024 * 1024, backups: int = 5) -> None:
    """Configure the application logger.

    Args:
        level: Console log level (DEBUG/INFO/WARNING/ERROR/CRITICAL).
        max_bytes: Max size of a single log file before rotation.
        backups: Number of rotated backup files to keep.
    """
    _LOGS_DIR.mkdir(exist_ok=True)

    numeric_level = getattr(logging, level.upper(), logging.INFO)

    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()
    logger.propagate = False

    formatter = logging.Formatter(_FORMAT, datefmt=_DATE_FORMAT)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(numeric_level)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    file_handler = RotatingFileHandler(
        _LOG_FILE, maxBytes=max_bytes, backupCount=backups, encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    logging.getLogger("telethon").setLevel(logging.WARNING)
