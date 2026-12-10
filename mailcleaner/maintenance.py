"""Learning from rescues and purging old quarantine. Only used when a mailbox is live."""
from __future__ import annotations

import logging

from .db import Database

log = logging.getLogger(__name__)


def detect_rescues(provider, db: Database, mailbox_name: str, on_event=None) -> int:
    """Messages we quarantined that the user moved back to the inbox -> allowlist sender (unreviewed)."""
    rows = db.quarantined(mailbox_name)
    if not rows:
        return 0
    still_quarantined = provider.quarantine_ids()
    rescued = 0
    for row in rows:
        mid = row["message_id"]
        if mid in still_quarantined:
            continue
        loc = provider.location(mid)
        if loc == "inbox":
            db.set_status(mailbox_name, mid, "rescued")
            if row["sender"]:
                db.add_allow(row["sender"], "address", "rescue", reviewed=False)
            rescued += 1
            if on_event:
                on_event({"kind": "rescue", "mailbox": mailbox_name, "sender": row["sender"], "subject": row["subject"],
                          "sentence": f"You moved “{row['subject']}” back to your inbox, so {row['sender']} is now "
                                      "kept. Check it on the Allowlist page."})
            log.info("[%s] rescue detected: %s -> allowlisted", mailbox_name, row["sender"])
        elif loc != "quarantine":
            # Moved elsewhere or deleted by the user; stop tracking it.
            db.set_status(mailbox_name, mid, "moved")
    return rescued


def purge(provider, db: Database, mailbox_name: str, retention_days: int, on_event=None) -> int:
    """Move quarantined messages older than retention_days to Trash (recoverable)."""
    rows = db.quarantined(mailbox_name, older_than_days=retention_days)
    if not rows:
        return 0
    still_quarantined = provider.quarantine_ids()
    purged = 0
    for row in rows:
        mid = row["message_id"]
        if mid not in still_quarantined:
            continue
        provider.trash(mid)
        db.set_status(mailbox_name, mid, "trashed")
        purged += 1
    if purged and on_event:
        on_event({"kind": "purge", "mailbox": mailbox_name,
                  "sentence": f"Moved {purged} email{'s' if purged != 1 else ''} that sat in Quarantine for "
                              f"{retention_days} days to Trash. They're still recoverable there."})
    return purged
