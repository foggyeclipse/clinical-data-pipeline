"""Local configuration loading for the Pipeline command-line tools.

Environment variables take precedence over values in the local ``.env`` file.
The file is intentionally optional so CI and offline tests need no local secrets.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Do not override variables supplied by the process (e.g. GitHub Actions).
load_dotenv(PROJECT_ROOT / ".env", override=False)


def get_database_config(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return PostgreSQL connection settings without exposing credentials."""
    source = os.environ if environ is None else environ
    return {
        "host": source.get("MED804_HOST", "localhost"),
        "database": source.get("MED804_DB", "med804"),
        "user": source.get("MED804_USER", "postgres"),
        "password": source.get("MED804_PASS", ""),
    }


def get_prr_xlsx_path(environ: Mapping[str, str] | None = None) -> Path | None:
    """Return the optional local PRR workbook path from the environment."""
    source = os.environ if environ is None else environ
    value = source.get("PRR_XLSX_PATH", "").strip()
    return Path(value).expanduser() if value else None
