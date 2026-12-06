"""Logging configuration.

Logs record *what happened* (events, sizes, timings, errors) but never cell values,
column samples, or secrets. A redaction filter masks anything that looks like an
API key or an e-mail address as a defence in depth.
"""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler

from .config import settings

_SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)\S+"),
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
]


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        for pat in _SECRET_PATTERNS:
            msg = pat.sub("[REDACTED]", msg)
        record.msg, record.args = msg, ()
        return True


_configured = False


def get_logger(name: str) -> logging.Logger:
    global _configured
    if not _configured:
        root = logging.getLogger("datapulse")
        root.setLevel(logging.INFO)
        fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s | %(message)s")
        stream = logging.StreamHandler()
        stream.setFormatter(fmt)
        stream.addFilter(RedactingFilter())
        root.addHandler(stream)
        try:
            settings.log_dir.mkdir(parents=True, exist_ok=True)
            fh = RotatingFileHandler(settings.log_dir / "datapulse.log", maxBytes=2_000_000, backupCount=3)
            fh.setFormatter(fmt)
            fh.addFilter(RedactingFilter())
            root.addHandler(fh)
        except OSError:  # read-only FS: keep console logging only
            pass
        root.propagate = False
        _configured = True
    return logging.getLogger(f"datapulse.{name}")
