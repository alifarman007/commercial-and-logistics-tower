"""Logging that survives any file name on any console."""

import logging
import sys


def configure_logging(level: str) -> None:
    for stream in (sys.stdout, sys.stderr):
        # A Windows console may use a legacy code page; a Bengali file name must not break a log line.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", force=True)
    for noisy in ("httpx", "httpx2", "httpcore", "httpcore2", "openai", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
