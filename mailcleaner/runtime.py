"""Build the runtime Config from the database and the secret store (v2: no config.toml)."""
from __future__ import annotations

from pathlib import Path

from .config import Config, DashboardConfig, MailboxConfig
from .db import Database
from .vault import SecretStore, app_password_key

# Every setting the dashboard can change, with its default (stored as text in the settings table).
SETTINGS_DEFAULTS: dict[str, str] = {
    "ollama_url": "http://localhost:11434",
    "model": "qwen2.5:7b",
    "threshold": "0.85",
    "poll_minutes": "10",
    "retention_days": "30",
    "backfill_days": "30",
    "body_chars": "2000",
    "use_gpu": "1",
    "unload_after_check": "0",
    "paused": "0",
    "dashboard_port": "8765",
    "allow_network": "1",       # phone/LAN access; set by the installer checkbox
    "report_enabled": "1",
    "report_day": "6",          # Monday=0 ... Sunday=6
    "report_time": "09:00",
    "last_report_at": "",
    "seen_version": "",
    "auto_update": "0",         # install new versions automatically (off: just tell me)
    "update_info": "",          # last update check, JSON  # last version whose "What's new" was shown
}

BOOL_KEYS = {"use_gpu", "unload_after_check", "paused", "report_enabled", "allow_network", "auto_update"}


def get(db: Database, key: str) -> str:
    return db.get_setting(key, SETTINGS_DEFAULTS.get(key, "")) or ""


def get_bool(db: Database, key: str) -> bool:
    return get(db, key) == "1"


def all_settings(db: Database) -> dict:
    out = {}
    for key in SETTINGS_DEFAULTS:
        val = get(db, key)
        out[key] = (val == "1") if key in BOOL_KEYS else val
    return out


def mailbox_config(row: dict, vault: SecretStore) -> MailboxConfig:
    return MailboxConfig(
        name=row["name"], kind=row["kind"], dry_run=bool(row["dry_run"]),
        quarantine_name=row.get("quarantine_name") or "Quarantine",
        credentials_file=row.get("credentials_file") or "", client_id=row.get("client_id") or "",
        username=row.get("address") or "", app_password=vault.get(app_password_key(row["name"]), "") or "",
        id=row.get("id"), enabled=bool(row.get("enabled", True)),
    )


def load_config(db: Database, vault: SecretStore, data_dir: Path | None = None) -> Config:
    cfg = Config(
        ollama_url=get(db, "ollama_url"), model=get(db, "model"), threshold=float(get(db, "threshold")),
        poll_minutes=int(get(db, "poll_minutes")), retention_days=int(get(db, "retention_days")),
        backfill_days=int(get(db, "backfill_days")), body_chars=int(get(db, "body_chars")),
        use_gpu=get_bool(db, "use_gpu"), unload_after_check=get_bool(db, "unload_after_check"),
        data_dir=data_dir or db.path.parent,
        dashboard=DashboardConfig(port=int(get(db, "dashboard_port"))),
    )
    cfg.mailboxes = [mailbox_config(r, vault) for r in db.mailboxes()]
    return cfg
