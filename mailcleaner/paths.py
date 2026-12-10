"""Where Mail Cleaner keeps its data."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "Mail Cleaner"
V1_LOCATIONS = (Path(r"C:\mail-cleaner\mail-cleaner"), Path(r"C:\mail-cleaner"))


def data_dir() -> Path:
    """%ProgramData%\\Mail Cleaner on Windows, ./data elsewhere; MAILCLEANER_DATA overrides both."""
    override = os.environ.get("MAILCLEANER_DATA")
    if override:
        return Path(override)
    if sys.platform == "win32":
        return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / APP_NAME
    return Path("data").resolve()


def db_path(base: Path | None = None) -> Path:
    return (base or data_dir()) / "mailcleaner.db"


def secrets_path(base: Path | None = None) -> Path:
    return (base or data_dir()) / "secrets.bin"


def log_dir(base: Path | None = None) -> Path:
    return (base or data_dir()) / "logs"


def import_marker(base: Path | None = None) -> Path:
    """Written by the installer: a text file holding the v1 folder to import on first start."""
    return (base or data_dir()) / "import_from.txt"
