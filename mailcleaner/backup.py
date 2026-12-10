"""Backup & restore of your setup: settings, filters, email types, allowlist and the mailbox list.

Passwords, app passwords, sign-in tokens and the Discord link live in the encrypted vault and are never
written to a backup. Restoring adds missing mailboxes (they then need their password or sign-in), merges
the allowlist and email types, and replaces the filters and settings with the ones in the file.
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import runtime
from .db import Database

FORMAT = 1
APP = "Mail Cleaner"
# Settings that describe this machine's state rather than your preferences stay out of backups.
SKIP_SETTINGS = {"paused", "last_report_at", "dashboard_port", "seen_version", "allow_network", "update_info"}
RULE_FIELDS = ("name", "enabled", "builtin", "match", "timing", "days", "actions")
MAILBOX_FIELDS = ("name", "kind", "address", "client_id", "quarantine_name", "dry_run", "enabled")
KINDS = {"gmail_imap", "gmail", "outlook"}


class BackupError(ValueError):
    """The file isn't a Mail Cleaner backup, or is damaged. The message is shown to the user."""


def export(db: Database, version: str) -> dict:
    settings = {k: v for k, v in runtime.all_settings(db).items() if k not in SKIP_SETTINGS}
    return {
        "app": APP, "format": FORMAT, "version": version,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "settings": {k: (("1" if v else "0") if isinstance(v, bool) else str(v)) for k, v in settings.items()},
        "custom_types": db.custom_types(),
        "rules": [{k: r.get(k) for k in RULE_FIELDS} for r in db.rules()],
        "allowlist": [{"pattern": a["pattern"], "kind": a["kind"], "source": a["source"]} for a in db.allowlist()],
        "mailboxes": [{k: m.get(k) for k in MAILBOX_FIELDS} for m in db.mailboxes()],
    }


def _check(data) -> dict:
    if not isinstance(data, dict) or data.get("app") != APP:
        raise BackupError("That file isn't a Mail Cleaner backup.")
    if int(data.get("format") or 0) > FORMAT:
        raise BackupError("This backup is from a newer Mail Cleaner. Update first, then restore it.")
    for key, kind in (("settings", dict), ("custom_types", dict), ("rules", list), ("allowlist", list),
                      ("mailboxes", list)):
        if not isinstance(data.get(key, kind()), kind):
            raise BackupError("This backup file is damaged (the " + key.replace("_", " ") + " part is unreadable).")
    return data


def inspect(db: Database, data) -> dict:
    """What restoring would do, in counts, before anything changes."""
    data = _check(data)
    have_boxes = {m["name"] for m in db.mailboxes()}
    have_allow = {a["pattern"] for a in db.allowlist()}
    boxes = [m for m in data.get("mailboxes", []) if isinstance(m, dict) and m.get("kind") in KINDS]
    new_boxes = [m["name"] for m in boxes if m.get("name") and m["name"] not in have_boxes]
    return {
        "exported_at": data.get("exported_at"), "version": data.get("version"),
        "rules": len(data.get("rules", [])), "types": len(data.get("custom_types", {})),
        "allow_new": sum(1 for a in data.get("allowlist", []) if isinstance(a, dict) and a.get("pattern") not in have_allow),
        "mailboxes_new": new_boxes, "settings": len(data.get("settings", {})),
    }


def restore(db: Database, data) -> dict:
    summary = inspect(db, data)
    # Settings: only known keys, never the machine-state ones.
    for k, v in data.get("settings", {}).items():
        if k in runtime.SETTINGS_DEFAULTS and k not in SKIP_SETTINGS:
            db.set_setting(k, str(v))
    for name, desc in data.get("custom_types", {}).items():
        if isinstance(name, str) and name.strip() and isinstance(desc, str):
            db.save_custom_type(name.strip(), desc)
    for a in data.get("allowlist", []):
        if isinstance(a, dict) and a.get("pattern") and a.get("kind") in ("address", "domain"):
            db.add_allow(a["pattern"], a["kind"], a.get("source") or "backup")
    # Filters: the backup's list replaces yours, in its order. The built-in ads filter can't be deleted,
    # so it's updated in place (on/off) and keeps its slot in the order.
    current = db.rules()
    builtin = {r["builtin"]: r for r in current if r.get("builtin")}
    for r in current:
        if not r.get("builtin"):
            db.delete_rule(r["id"])
    order = []
    for r in data.get("rules", []):
        if not isinstance(r, dict):
            continue
        if r.get("builtin"):
            mine = builtin.get(r["builtin"])
            if mine:
                db.save_rule({**mine, "enabled": r.get("enabled", True)})
                order.append(mine["id"])
            continue
        order.append(db.save_rule({k: r.get(k) for k in RULE_FIELDS if k != "builtin"}))
    order += [r["id"] for r in builtin.values() if r["id"] not in order]
    db.reorder_rules(order)
    # Mailboxes: add the ones you don't have. Existing ones are left alone so working sign-ins aren't touched.
    for m in data.get("mailboxes", []):
        if isinstance(m, dict) and m.get("name") in summary["mailboxes_new"]:
            db.add_mailbox(**{k: m[k] for k in MAILBOX_FIELDS if k in m and m[k] is not None})
    return summary
