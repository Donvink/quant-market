"""
config/loader.py
────────────────
Loads settings.yaml and exposes a typed Settings object.
Also reads optional .env overrides.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# ── locate project root (two levels up from this file) ───────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        import yaml  # optional; fallback to manual parse below
        with open(path) as f:
            return yaml.safe_load(f) or {}
    except ImportError:
        # Pure-stdlib fallback: very minimal YAML (key: value only)
        data: dict = {}
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and ":" in line:
                    k, _, v = line.partition(":")
                    data[k.strip()] = v.strip()
        return data


class _Section:
    """Dot-accessible dict wrapper."""
    def __init__(self, d: dict):
        for k, v in d.items():
            setattr(self, k, _Section(v) if isinstance(v, dict) else v)

    def get(self, key: str, default=None):
        return getattr(self, key, default)


class Settings:
    def __init__(self, config_path: Path | None = None):
        path = config_path or PROJECT_ROOT / "config" / "settings.yaml"
        raw = _load_yaml(path)

        self.database   = _Section(raw.get("database", {}))
        self.sec_edgar  = _Section(raw.get("sec_edgar", {}))
        self.nlp        = _Section(raw.get("nlp", {}))
        self.scheduler  = _Section(raw.get("scheduler", {}))
        self.api        = _Section(raw.get("api", {}))
        self.logging    = _Section(raw.get("logging", {}))

        # Allow env-var overrides for secrets
        self.sec_edgar.user_agent = os.getenv(
            "SEC_USER_AGENT", self.sec_edgar.get("user_agent", "")
        )

    @property
    def db_path(self) -> Path:
        p = Path(self.database.get("path", "data/db/market_news.db"))
        if not p.is_absolute():
            p = PROJECT_ROOT / p
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def project_root(self) -> Path:
        return PROJECT_ROOT


# Singleton
settings = Settings()
