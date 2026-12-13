"""Logging configuration: structured lines to stdout and a rotating file."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from . import config


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure the ``busawful`` logger once and return it.

    Emits to stdout and to a size-rotating file (``logs/recorder.log``). Safe to
    call more than once — handlers are only attached on the first call.
    """
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("busawful")
    logger.setLevel(level)
    if logger.handlers:  # already configured
        return logger

    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )

    stream = logging.StreamHandler()  # stdout/stderr per default (stderr)
    stream.setFormatter(fmt)
    logger.addHandler(stream)

    file_handler = RotatingFileHandler(
        config.LOG_FILE,
        maxBytes=config.LOG_MAX_BYTES,
        backupCount=config.LOG_BACKUP_COUNT,
    )
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    logger.propagate = False
    return logger
