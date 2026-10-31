"""Logging with a safety net that hides secret-looking values.

The redaction filter masks the *values* of environment variables whose names
contain words like KEY, TOKEN, SECRET or PASSWORD. It is a safety net, not a
guarantee: the real protection is never printing secrets in the first place.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Mapping, Optional, Union

LOGGER_NAME = "docuauto"
SECRET_NAME_HINTS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL")
MIN_SECRET_LENGTH = 6
REDACTED = "***REDACTED***"

_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"
_DATE_FORMAT = "%H:%M:%S"


class RedactingFilter(logging.Filter):
    def __init__(self, environ: Optional[Mapping[str, str]] = None) -> None:
        super().__init__()
        self._environ = environ

    def _secret_values(self) -> list:
        environ = os.environ if self._environ is None else self._environ
        values = [
            value
            for name, value in environ.items()
            if any(hint in name.upper() for hint in SECRET_NAME_HINTS)
            and len(value) >= MIN_SECRET_LENGTH
        ]
        # Longest first so a secret containing another secret is fully masked.
        return sorted(values, key=len, reverse=True)

    def scrub(self, message: str) -> str:
        for secret in self._secret_values():
            message = message.replace(secret, REDACTED)
        return message

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        changed = False
        for secret in self._secret_values():
            if secret in message:
                message = message.replace(secret, REDACTED)
                changed = True
        if changed:
            record.msg = message
            record.args = ()
        return True


def setup_logging(level: str = "INFO") -> logging.Logger:
    """Configure the project logger (console output). Safe to call repeatedly."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter(_FORMAT, _DATE_FORMAT))
    console.addFilter(RedactingFilter())
    logger.addHandler(console)
    return logger


def attach_file_handler(logger: logging.Logger, path: Union[str, Path]) -> logging.Handler:
    """Also write log lines to a file (one per job). Returns the handler."""
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    handler.addFilter(RedactingFilter())
    logger.addHandler(handler)
    return handler


def detach_handler(logger: logging.Logger, handler: logging.Handler) -> None:
    logger.removeHandler(handler)
    handler.close()


def redact_text(text: str, environ: Optional[Mapping[str, str]] = None) -> str:
    """Mask secret-looking environment values in any text before it is shown or saved."""
    return RedactingFilter(environ).scrub(text)
