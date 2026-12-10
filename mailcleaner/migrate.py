"""Import a v1 install (config.toml + data folder) into v2's database and secret store."""
from __future__ import annotations

import logging
import shutil
import sqlite3
from pathlib import Path

from . import auth, paths
from .config import load_config as load_v1_config
from .db import Database
from .vault import SecretStore, app_password_key, token_cache_key

log = logging.getLogger(__name__)

PASSWORD_KEY = "dashboard_password_hash"
SETTING_KEYS = ("ollama_url", "model", "threshold", "poll_minutes", "retention_days", "backfill_days", "body_chars")


def find_v1() -> Path | None:
    for folder in paths.V1_LOCATIONS:
        if (folder / "config.toml").is_file():
            return folder
    return None


def _has_history(db: Database) -> bool:
    with sqlite3.connect(db.path) as c:
        try:
            return c.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] > 0
        except sqlite3.Error:
            return False


def upgrade_schema(db: Database) -> None:
    db.init()


def import_v1(folder: str | Path, db: Database, vault: SecretStore) -> dict:
    """Bring a v1 setup across. Safe to run more than once: existing v2 data always wins."""
    folder = Path(folder)
    cfg_path = folder / "config.toml"
    if not cfg_path.is_file():
        raise FileNotFoundError(f"No config.toml in {folder}")
    v1 = load_v1_config(cfg_path)
    summary = {"history": False, "mailboxes": [], "password": False, "settings": []}

    db.init()
    v1_db = v1.data_dir / "mailcleaner.db"
    if v1_db.is_file() and v1_db.resolve() != db.path.resolve() and not _has_history(db):
        src = sqlite3.connect(v1_db)
        dst = sqlite3.connect(db.path)
        try:
            src.backup(dst)  # consistent copy even if v1 is still running
        finally:
            src.close(); dst.close()
        db.init()  # add v2 tables/columns to the copied v1 database
        summary["history"] = True

    for key in SETTING_KEYS:
        if db.get_setting(key) is None:
            db.set_setting(key, getattr(v1, key))
            summary["settings"].append(key)
    if db.get_setting("dashboard_port") is None:
        db.set_setting("dashboard_port", v1.dashboard.port)

    existing = {m["name"] for m in db.mailboxes()}
    for mb in v1.mailboxes:
        if mb.name in existing:
            continue
        override = db.get_setting(f"dry_run:{mb.name}")  # v1 dashboard toggle beats config.toml
        dry_run = mb.dry_run if override is None else override == "1"
        db.add_mailbox(name=mb.name, kind=mb.kind, address=mb.username, client_id=mb.client_id,
                       credentials_file=mb.credentials_file, quarantine_name=mb.quarantine_name,
                       dry_run=dry_run, enabled=True)
        if mb.app_password:
            vault.set(app_password_key(mb.name), mb.app_password.replace(" ", ""))
        token_file = v1.token_path(mb.name)
        if token_file.is_file():
            if mb.kind == "outlook":
                vault.set(token_cache_key(mb.name), token_file.read_text(encoding="utf-8"))
            else:  # Gmail OAuth token stays a file next to the database
                dest = db.path.parent / "tokens" / token_file.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(token_file, dest)
        summary["mailboxes"].append(mb.name)

    if v1.dashboard.password and not vault.get(PASSWORD_KEY):
        vault.set(PASSWORD_KEY, auth.hash_password(v1.dashboard.password))
        summary["password"] = True
    db.set_setting("imported_from", str(folder))
    log.info("Imported v1 setup from %s: %s", folder, summary)
    return summary


def run_marker_import(db: Database, vault: SecretStore, marker: Path) -> dict | None:
    """Called at app start: import the folder named in the installer's marker file, then remove it."""
    if not marker.is_file():
        return None
    # utf-8-sig: Windows PowerShell 5.1 writes a byte-order mark that would otherwise end up in the path
    folder = marker.read_text(encoding="utf-8-sig").strip().strip('"').strip()
    if db.mailboxes():  # 2.3: already set up (an update, not a first install); nothing to bring over
        log.info("Skipped the v1 import: Mail Cleaner is already set up")
        try:
            marker.unlink()
        except OSError:
            pass
        return {"skipped": True}
    try:
        return import_v1(folder, db, vault) if folder else None
    except Exception as e:
        log.error("v1 import from %s failed: %s", folder, e)
        return {"error": str(e)}
    finally:
        try:
            marker.unlink()
        except OSError:
            pass
