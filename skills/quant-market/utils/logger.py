"""
utils/logger.py
───────────────
Centralized logging with Rich console output + rotating file handler.
"""
from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

from config.loader import settings

_initialized = False

def _setup():
    global _initialized
    if _initialized:
        return
    _initialized = True

    cfg = settings.logging
    level = getattr(logging, cfg.get("level", "INFO").upper(), logging.INFO)

    # ── Root logger ──────────────────────────────────────────────────────────
    root = logging.getLogger()
    root.setLevel(level)

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler (try Rich, fall back to plain)
    try:
        from rich.logging import RichHandler
        console_handler = RichHandler(
            show_time=False, show_path=False, markup=True
        )
        console_handler.setFormatter(logging.Formatter("%(message)s"))
    except ImportError:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(fmt)

    # File handler (rotating)
    log_file = Path(cfg.get("file", "logs/market_news.log"))
    log_file.parent.mkdir(parents=True, exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(
        log_file,
        maxBytes=cfg.get("max_bytes", 10_485_760),
        backupCount=cfg.get("backup_count", 5),
    )
    file_handler.setFormatter(fmt)

    root.addHandler(console_handler)
    root.addHandler(file_handler)


def get_logger(name: str) -> logging.Logger:
    _setup()
    return logging.getLogger(name)
