"""SQLite storage: decisions, allowlist, contacts, settings, runs, mailboxes, filters, pending rules."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import Message, Verdict, bare_address

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY,
    mailbox TEXT NOT NULL,
    message_id TEXT NOT NULL,
    sender TEXT, sender_name TEXT, subject TEXT, received_at TEXT,
    category TEXT, confidence REAL, reason TEXT,
    action TEXT NOT NULL,
    status TEXT,
    created_at TEXT NOT NULL,
    acted_at TEXT,
    UNIQUE(mailbox, message_id)
);
CREATE INDEX IF NOT EXISTS ix_decisions_created ON decisions(created_at);
CREATE TABLE IF NOT EXISTS allowlist (
    id INTEGER PRIMARY KEY,
    pattern TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    reviewed INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contacts (
    mailbox TEXT NOT NULL, address TEXT NOT NULL,
    PRIMARY KEY(mailbox, address)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS state (
    mailbox TEXT NOT NULL, key TEXT NOT NULL, value TEXT,
    PRIMARY KEY(mailbox, key)
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, mailbox TEXT, started_at TEXT, finished_at TEXT,
    seen INTEGER DEFAULT 0, quarantined INTEGER DEFAULT 0, would_quarantine INTEGER DEFAULT 0,
    kept INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0, errors INTEGER DEFAULT 0,
    rescued INTEGER DEFAULT 0, purged INTEGER DEFAULT 0, error TEXT
);
-- v2 ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mailboxes (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    address TEXT NOT NULL DEFAULT '',
    client_id TEXT NOT NULL DEFAULT '',
    credentials_file TEXT NOT NULL DEFAULT '',
    quarantine_name TEXT NOT NULL DEFAULT 'Quarantine',
    dry_run INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rules (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    position INTEGER NOT NULL DEFAULT 0,
    builtin TEXT,
    match TEXT NOT NULL DEFAULT '{}',
    timing TEXT NOT NULL DEFAULT 'now',
    days INTEGER NOT NULL DEFAULT 0,
    actions TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS custom_types (name TEXT PRIMARY KEY, description TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pending (
    id INTEGER PRIMARY KEY,
    mailbox TEXT NOT NULL, message_id TEXT NOT NULL, rule_id INTEGER NOT NULL,
    timing TEXT NOT NULL, due_at TEXT, sender TEXT, subject TEXT, created_at TEXT NOT NULL,
    UNIQUE(mailbox, message_id, rule_id)
);
CREATE TABLE IF NOT EXISTS filter_log (
    id INTEGER PRIMARY KEY,
    mailbox TEXT, message_id TEXT, sender TEXT, subject TEXT,
    rule_name TEXT, action TEXT, detail TEXT, dry INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_filter_log_created ON filter_log(created_at);
"""

# Columns added after v1; added in place when an older database is opened.
ADDED_COLUMNS = {
    "decisions": {"tags": "TEXT", "filed": "TEXT", "rule": "TEXT"},
    "runs": {"filed": "INTEGER DEFAULT 0", "would_file": "INTEGER DEFAULT 0"},
}

RUN_COUNTERS = ("seen", "quarantined", "would_quarantine", "kept", "skipped",
                "errors", "rescued", "purged", "filed", "would_file")

ADS_RULE = {
    "name": "Ads go to Quarantine", "builtin": "ads", "enabled": True,
    "match": {"category": "ad"}, "timing": "now", "days": 0,
    "actions": [{"type": "quarantine"}],
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _rule_row(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["match"] = json.loads(d.get("match") or "{}")
    d["actions"] = json.loads(d.get("actions") or "[]")
    d["enabled"] = bool(d["enabled"])
    return d


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.RLock()

    @contextmanager
    def _conn(self):
        with self._lock:
            conn = sqlite3.connect(self.path, timeout=30)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    def init(self) -> None:
        """Create or upgrade the schema in place (safe to call on a v1 database)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
            for table, cols in ADDED_COLUMNS.items():
                have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
                for col, decl in cols.items():
                    if col not in have:
                        c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            if not c.execute("SELECT 1 FROM rules WHERE builtin='ads'").fetchone():
                c.execute("INSERT INTO rules (name, enabled, position, builtin, match, timing, days, actions, "
                          "created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                          (ADS_RULE["name"], 1, 0, "ads", json.dumps(ADS_RULE["match"]), "now", 0,
                           json.dumps(ADS_RULE["actions"]), now_iso()))

    # ---- decisions -------------------------------------------------------
    def record_decision(self, mailbox: str, msg: Message, verdict: Verdict | None, action: str,
                        filed: str | None = None, rule: str | None = None) -> None:
        status = {"quarantined": "quarantined", "filed": "filed"}.get(action)
        acted = now_iso() if status else None
        tags = ",".join(getattr(verdict, "tags", []) or []) if verdict else None
        with self._conn() as c:
            c.execute(
                """INSERT INTO decisions (mailbox, message_id, sender, sender_name, subject, received_at,
                       category, confidence, reason, action, status, created_at, acted_at, tags, filed, rule)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(mailbox, message_id) DO UPDATE SET
                       category=excluded.category, confidence=excluded.confidence, reason=excluded.reason,
                       action=excluded.action, status=excluded.status, created_at=excluded.created_at,
                       acted_at=excluded.acted_at, tags=excluded.tags, filed=excluded.filed, rule=excluded.rule""",
                (mailbox, msg.id, bare_address(msg.sender), msg.sender_name, msg.subject[:300],
                 msg.received_at.isoformat() if msg.received_at else None,
                 verdict.category if verdict else None, verdict.confidence if verdict else None,
                 verdict.reason[:300] if verdict else None, action, status, now_iso(), acted, tags, filed, rule),
            )

    def seen(self, mailbox: str, message_id: str) -> bool:
        with self._conn() as c:
            row = c.execute("SELECT action FROM decisions WHERE mailbox=? AND message_id=?",
                            (mailbox, message_id)).fetchone()
        return row is not None and row["action"] != "error"

    def decisions(self, limit: int = 200, mailbox: str | None = None, action: str | None = None,
                  offset: int = 0, actions: list[str] | None = None, status: str | None = None,
                  search: str | None = None, unacted: bool = False, filed_only: bool = False) -> list[dict]:
        q, args = "SELECT * FROM decisions WHERE 1=1", []
        if mailbox:
            q += " AND mailbox=?"; args.append(mailbox)
        if action:
            q += " AND action=?"; args.append(action)
        if actions:
            q += f" AND action IN ({','.join('?' * len(actions))})"; args += actions
        if status:
            q += " AND status=?"; args.append(status)
        if unacted:
            q += " AND status IS NULL"
        if filed_only:
            q += " AND filed IS NOT NULL"
        if search:
            like = f"%{search.lower()}%"
            q += " AND (lower(subject) LIKE ? OR lower(sender) LIKE ? OR lower(sender_name) LIKE ?)"
            args += [like, like, like]
        order = "acted_at DESC, id DESC" if status else "created_at DESC, id DESC"
        q += f" ORDER BY {order} LIMIT ? OFFSET ?"
        args += [limit, offset]
        with self._conn() as c:
            return [dict(r) for r in c.execute(q, args)]

    def decision(self, row_id: int) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM decisions WHERE id=?", (row_id,)).fetchone()
        return dict(r) if r else None

    def decision_for(self, mailbox: str, message_id: str) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM decisions WHERE mailbox=? AND message_id=?",
                          (mailbox, message_id)).fetchone()
        return dict(r) if r else None

    def quarantined(self, mailbox: str | None = None, older_than_days: int | None = None) -> list[dict]:
        q, args = "SELECT * FROM decisions WHERE status='quarantined'", []
        if mailbox:
            q += " AND mailbox=?"; args.append(mailbox)
        if older_than_days is not None:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=older_than_days)).isoformat(timespec="seconds")
            q += " AND acted_at <= ?"; args.append(cutoff)
        q += " ORDER BY acted_at DESC"
        with self._conn() as c:
            return [dict(r) for r in c.execute(q, args)]

    def set_status(self, mailbox: str, message_id: str, status: str, filed: str | None = None) -> None:
        with self._conn() as c:
            if filed is None:
                c.execute("UPDATE decisions SET status=?, acted_at=? WHERE mailbox=? AND message_id=?",
                          (status, now_iso(), mailbox, message_id))
            else:
                c.execute("UPDATE decisions SET status=?, acted_at=?, filed=? WHERE mailbox=? AND message_id=?",
                          (status, now_iso(), filed, mailbox, message_id))

    def counts(self) -> dict:
        with self._conn() as c:
            rows = c.execute("SELECT action, COUNT(*) n FROM decisions GROUP BY action").fetchall()
            q = c.execute("SELECT COUNT(*) FROM decisions WHERE status='quarantined'").fetchone()[0]
            pv = c.execute("SELECT COUNT(*) FROM decisions WHERE action='would_quarantine' "
                           "AND status IS NULL").fetchone()[0]
        out = {r["action"]: r["n"] for r in rows}
        out["in_quarantine"] = q
        out["preview"] = pv
        return out

    # ---- allowlist -------------------------------------------------------
    def add_allow(self, pattern: str, kind: str, source: str, reviewed: bool = True) -> None:
        pattern = pattern.strip().lower().lstrip("@")
        if kind not in ("address", "domain") or not pattern:
            raise ValueError("kind must be 'address' or 'domain' and pattern non-empty")
        with self._conn() as c:
            c.execute("INSERT OR IGNORE INTO allowlist (pattern, kind, source, reviewed, created_at) "
                      "VALUES (?,?,?,?,?)", (pattern, kind, source, int(reviewed), now_iso()))

    def remove_allow(self, allow_id: int) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM allowlist WHERE id=?", (allow_id,))

    def mark_reviewed(self, allow_id: int) -> None:
        with self._conn() as c:
            c.execute("UPDATE allowlist SET reviewed=1 WHERE id=?", (allow_id,))

    def allowlist(self) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM allowlist ORDER BY reviewed, created_at DESC")]

    def is_allowed(self, address: str) -> bool:
        addr = bare_address(address)
        if not addr:
            return False
        domain = addr.rsplit("@", 1)[-1]
        with self._conn() as c:
            rows = c.execute("SELECT pattern, kind FROM allowlist").fetchall()
        for r in rows:
            if r["kind"] == "address" and r["pattern"] == addr:
                return True
            if r["kind"] == "domain" and (domain == r["pattern"] or domain.endswith("." + r["pattern"])):
                return True
        return False

    # ---- contacts --------------------------------------------------------
    def add_contacts(self, mailbox: str, addresses) -> None:
        with self._conn() as c:
            c.executemany("INSERT OR IGNORE INTO contacts (mailbox, address) VALUES (?,?)",
                          [(mailbox, bare_address(a)) for a in addresses if bare_address(a)])

    def is_contact(self, mailbox: str, address: str) -> bool:
        with self._conn() as c:
            return c.execute("SELECT 1 FROM contacts WHERE mailbox=? AND address=?",
                             (mailbox, bare_address(address))).fetchone() is not None

    def contact_count(self, mailbox: str) -> int:
        with self._conn() as c:
            return c.execute("SELECT COUNT(*) FROM contacts WHERE mailbox=?", (mailbox,)).fetchone()[0]

    # ---- settings / state ------------------------------------------------
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._conn() as c:
            r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set_setting(self, key: str, value) -> None:
        with self._conn() as c:
            c.execute("INSERT INTO settings (key, value) VALUES (?,?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    def get_state(self, mailbox: str, key: str) -> str | None:
        with self._conn() as c:
            r = c.execute("SELECT value FROM state WHERE mailbox=? AND key=?", (mailbox, key)).fetchone()
        return r["value"] if r else None

    def set_state(self, mailbox: str, key: str, value: str) -> None:
        with self._conn() as c:
            c.execute("INSERT INTO state (mailbox, key, value) VALUES (?,?,?) "
                      "ON CONFLICT(mailbox, key) DO UPDATE SET value=excluded.value", (mailbox, key, value))

    # ---- runs ------------------------------------------------------------
    def start_run(self, mailbox: str) -> int:
        with self._conn() as c:
            return c.execute("INSERT INTO runs (mailbox, started_at) VALUES (?,?)",
                             (mailbox, now_iso())).lastrowid

    def finish_run(self, run_id: int, counts: dict, error: str | None = None) -> None:
        sets = ", ".join(f"{k}=?" for k in RUN_COUNTERS)
        vals = [int(counts.get(k, 0)) for k in RUN_COUNTERS]
        with self._conn() as c:
            c.execute(f"UPDATE runs SET finished_at=?, {sets}, error=? WHERE id=?",
                      [now_iso(), *vals, error, run_id])

    def runs(self, limit: int = 50) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,))]

    def last_run(self, mailbox: str) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM runs WHERE mailbox=? ORDER BY id DESC LIMIT 1", (mailbox,)).fetchone()
        return dict(r) if r else None

    # ---- mailboxes -------------------------------------------------------
    MAILBOX_FIELDS = ("name", "kind", "address", "client_id", "credentials_file", "quarantine_name",
                      "dry_run", "enabled")

    def mailboxes(self) -> list[dict]:
        with self._conn() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM mailboxes ORDER BY id")]
        for r in rows:
            r["dry_run"], r["enabled"] = bool(r["dry_run"]), bool(r["enabled"])
        return rows

    def mailbox(self, name: str) -> dict | None:
        return next((m for m in self.mailboxes() if m["name"] == name), None)

    def add_mailbox(self, **fields) -> int:
        data = {k: fields[k] for k in self.MAILBOX_FIELDS if k in fields}
        for k in ("dry_run", "enabled"):
            if k in data:
                data[k] = int(bool(data[k]))
        cols = ", ".join([*data, "created_at"])
        with self._conn() as c:
            return c.execute(f"INSERT INTO mailboxes ({cols}) VALUES ({','.join('?' * (len(data) + 1))})",
                             [*data.values(), now_iso()]).lastrowid

    def update_mailbox(self, mailbox_id: int, **fields) -> None:
        data = {k: fields[k] for k in self.MAILBOX_FIELDS if k in fields and k != "name"}
        for k in ("dry_run", "enabled"):
            if k in data:
                data[k] = int(bool(data[k]))
        if not data:
            return
        with self._conn() as c:
            c.execute(f"UPDATE mailboxes SET {', '.join(f'{k}=?' for k in data)} WHERE id=?",
                      [*data.values(), mailbox_id])

    def delete_mailbox(self, mailbox_id: int) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM mailboxes WHERE id=?", (mailbox_id,))

    # ---- rules -----------------------------------------------------------
    def rules(self, enabled_only: bool = False) -> list[dict]:
        q = "SELECT * FROM rules" + (" WHERE enabled=1" if enabled_only else "") + " ORDER BY position, id"
        with self._conn() as c:
            return [_rule_row(r) for r in c.execute(q)]

    def rule(self, rule_id: int) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM rules WHERE id=?", (rule_id,)).fetchone()
        return _rule_row(r) if r else None

    def save_rule(self, rule: dict) -> int:
        vals = (rule.get("name") or "Untitled filter", int(bool(rule.get("enabled", True))),
                json.dumps(rule.get("match") or {}), rule.get("timing") or "now", int(rule.get("days") or 0),
                json.dumps(rule.get("actions") or []))
        with self._conn() as c:
            if rule.get("id"):
                c.execute("UPDATE rules SET name=?, enabled=?, match=?, timing=?, days=?, actions=? WHERE id=?",
                          (*vals, rule["id"]))
                return int(rule["id"])
            pos = c.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM rules").fetchone()[0]
            return c.execute("INSERT INTO rules (name, enabled, match, timing, days, actions, position, created_at)"
                             " VALUES (?,?,?,?,?,?,?,?)", (*vals, pos, now_iso())).lastrowid

    def delete_rule(self, rule_id: int) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM rules WHERE id=? AND builtin IS NULL", (rule_id,))
            c.execute("DELETE FROM pending WHERE rule_id=?", (rule_id,))

    def reorder_rules(self, ids: list[int]) -> None:
        with self._conn() as c:
            for pos, rid in enumerate(ids):
                c.execute("UPDATE rules SET position=? WHERE id=?", (pos, int(rid)))

    # ---- custom types ----------------------------------------------------
    def custom_types(self) -> dict[str, str]:
        with self._conn() as c:
            return {r["name"]: r["description"] for r in c.execute("SELECT * FROM custom_types ORDER BY name")}

    def save_custom_type(self, name: str, description: str) -> None:
        name = name.strip()
        if not name or not description.strip():
            raise ValueError("A type needs a name and a description")
        with self._conn() as c:
            c.execute("INSERT INTO custom_types (name, description) VALUES (?,?) "
                      "ON CONFLICT(name) DO UPDATE SET description=excluded.description", (name, description.strip()))

    def delete_custom_type(self, name: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM custom_types WHERE name=?", (name,))

    # ---- pending (delayed filter actions) --------------------------------
    def add_pending(self, mailbox: str, message_id: str, rule_id: int, timing: str, due_at: str | None,
                    sender: str = "", subject: str = "") -> None:
        with self._conn() as c:
            c.execute("INSERT OR IGNORE INTO pending (mailbox, message_id, rule_id, timing, due_at, sender, subject, "
                      "created_at) VALUES (?,?,?,?,?,?,?,?)",
                      (mailbox, message_id, rule_id, timing, due_at, sender, subject[:300], now_iso()))

    def pending(self, mailbox: str) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM pending WHERE mailbox=? ORDER BY id", (mailbox,))]

    def drop_pending(self, pending_id: int) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM pending WHERE id=?", (pending_id,))

    def pending_count(self) -> int:
        with self._conn() as c:
            return c.execute("SELECT COUNT(*) FROM pending").fetchone()[0]

    # ---- filter log ------------------------------------------------------
    def log_filter(self, mailbox: str, message_id: str, sender: str, subject: str, rule_name: str,
                   action: str, detail: str = "", dry: bool = False) -> None:
        with self._conn() as c:
            c.execute("INSERT INTO filter_log (mailbox, message_id, sender, subject, rule_name, action, detail, dry, "
                      "created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                      (mailbox, message_id, bare_address(sender), (subject or "")[:300], rule_name, action, detail,
                       int(dry), now_iso()))

    def filter_log(self, limit: int = 200, since: str | None = None) -> list[dict]:
        q, args = "SELECT * FROM filter_log", []
        if since:
            q += " WHERE created_at >= ?"; args.append(since)
        q += " ORDER BY id DESC LIMIT ?"; args.append(limit)
        with self._conn() as c:
            return [dict(r) for r in c.execute(q, args)]

    # ---- reporting -------------------------------------------------------
    def daily_counts(self, since: str) -> list[dict]:
        """Per local day since an ISO timestamp: emails checked, ads caught, emails filed (live or dry run)."""
        with self._conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT date(created_at, 'localtime') AS day, COUNT(*) AS checked, "
                "SUM(action IN ('quarantined','would_quarantine')) AS ads, "
                "SUM(action IN ('filed','would_file')) AS filed "
                "FROM decisions WHERE created_at >= ? GROUP BY day ORDER BY day", (since,))]

    def preview_counts(self) -> dict[str, int]:
        """Dry-run emails per mailbox that would have been moved and haven't been dealt with yet."""
        with self._conn() as c:
            return {r["mailbox"]: r["n"] for r in c.execute(
                "SELECT mailbox, COUNT(*) n FROM decisions WHERE action='would_quarantine' AND status IS NULL "
                "GROUP BY mailbox")}

    def stats_since(self, since: str) -> dict:
        """Per-mailbox counts and top quarantined senders since an ISO timestamp."""
        with self._conn() as c:
            per = {}
            for r in c.execute("SELECT mailbox, action, COUNT(*) n FROM decisions WHERE created_at >= ? "
                               "GROUP BY mailbox, action", (since,)):
                per.setdefault(r["mailbox"], {})[r["action"]] = r["n"]
            for r in c.execute("SELECT mailbox, COUNT(*) n FROM decisions WHERE status='rescued' AND acted_at >= ? "
                               "GROUP BY mailbox", (since,)):
                per.setdefault(r["mailbox"], {})["rescued"] = r["n"]
            filed = [dict(r) for r in c.execute(
                "SELECT mailbox, rule_name, COUNT(*) n FROM filter_log WHERE created_at >= ? AND dry=0 "
                "AND action='move' GROUP BY mailbox, rule_name ORDER BY n DESC", (since,))]
            top = [dict(r) for r in c.execute(
                "SELECT sender, COUNT(*) n FROM decisions WHERE action IN ('quarantined','would_quarantine') "
                "AND created_at >= ? GROUP BY sender ORDER BY n DESC LIMIT 5", (since,))]
        return {"per_mailbox": per, "filed": filed, "top_senders": top}
