"""Runtime configuration objects, plus the v1 config.toml loader (used by the v1 import)."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class MailboxConfig:
    name: str
    kind: str  # "gmail_imap" (app password), "gmail" (Google Cloud OAuth) or "outlook"
    dry_run: bool = True
    quarantine_name: str = "Quarantine"
    credentials_file: str = ""  # Gmail: OAuth client JSON from Google Cloud
    client_id: str = ""  # Outlook: Azure app (client) id
    username: str = ""  # Gmail IMAP: full Gmail address
    app_password: str = ""  # Gmail IMAP: 16-character Google app password
    id: int | None = None  # v2: row id in the mailboxes table
    enabled: bool = True  # v2: disabled mailboxes are skipped


@dataclass
class DashboardConfig:
    host: str = "0.0.0.0"
    port: int = 8765
    password: str = ""


@dataclass
class Config:
    ollama_url: str = "http://localhost:11434"
    model: str = "qwen2.5:7b"
    threshold: float = 0.85
    poll_minutes: int = 10
    retention_days: int = 30
    backfill_days: int = 30
    body_chars: int = 2000
    use_gpu: bool = True  # v2: False sends num_gpu=0 so Ollama runs on CPU only
    unload_after_check: bool = False  # v2: free GPU memory after every check
    data_dir: Path = Path("data")
    dashboard: DashboardConfig = field(default_factory=DashboardConfig)
    mailboxes: list[MailboxConfig] = field(default_factory=list)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "mailcleaner.db"

    def token_path(self, mailbox: str) -> Path:
        return self.data_dir / "tokens" / f"{mailbox}.json"

    def mailbox(self, name: str) -> MailboxConfig:
        for mb in self.mailboxes:
            if mb.name == name:
                return mb
        raise KeyError(f"No mailbox named {name!r} in config")


def load_config(path: str | Path) -> Config:
    path = Path(path)
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    base = path.parent
    cfg = Config()
    for key in ("ollama_url", "model", "threshold", "poll_minutes",
                "retention_days", "backfill_days", "body_chars"):
        if key in raw:
            setattr(cfg, key, type(getattr(cfg, key))(raw[key]))
    data_dir = Path(raw.get("data_dir", "data"))
    cfg.data_dir = data_dir if data_dir.is_absolute() else base / data_dir
    dash = raw.get("dashboard", {})
    cfg.dashboard = DashboardConfig(
        host=dash.get("host", "0.0.0.0"),
        port=int(dash.get("port", 8765)),
        password=dash.get("password", ""),
    )
    for mb in raw.get("mailbox", []):
        creds = mb.get("credentials_file", "")
        if creds and not Path(creds).is_absolute():
            creds = str(base / creds)
        cfg.mailboxes.append(MailboxConfig(
            name=mb["name"], kind=mb["kind"], dry_run=bool(mb.get("dry_run", True)),
            quarantine_name=mb.get("quarantine_name", "Quarantine"),
            credentials_file=creds, client_id=mb.get("client_id", ""),
            username=mb.get("username", ""), app_password=mb.get("app_password", ""),
        ))
    return cfg
