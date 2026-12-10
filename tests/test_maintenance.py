import sqlite3

from mailcleaner.engine import run_mailbox
from mailcleaner.maintenance import detect_rescues, purge
from mailcleaner.providers.fake import FakeProvider

from .conftest import ScriptedClassifier, make_msg


def test_rescue_adds_unreviewed_allow_and_not_requarantined(db, cfg):
    p = FakeProvider("gmail", [make_msg("a", sender="news@store.com")])
    run_mailbox(p, db, ScriptedClassifier(), cfg.mailboxes[0], cfg)
    assert p.where["a"] == "quarantine"
    p.where["a"] = "inbox"  # the user drags it back in the mail app
    assert detect_rescues(p, db, "gmail") == 1
    allow = db.allowlist()
    assert allow[0]["pattern"] == "news@store.com" and allow[0]["reviewed"] == 0
    assert db.decisions()[0]["status"] == "rescued"
    p.add(make_msg("b", sender="news@store.com"))
    run_mailbox(p, db, ScriptedClassifier(), cfg.mailboxes[0], cfg)
    assert p.where["a"] == "inbox" and p.where["b"] == "inbox"


def _age(db, mid, days):
    with sqlite3.connect(db.path) as c:
        c.execute("UPDATE decisions SET acted_at=datetime('now', ?) WHERE message_id=?", (f"-{days} days", mid))


def test_purge_trashes_old_only(db, cfg):
    p = FakeProvider("gmail", [make_msg("old"), make_msg("new")])
    run_mailbox(p, db, ScriptedClassifier(), cfg.mailboxes[0], cfg)
    _age(db, "old", 31)
    assert purge(p, db, "gmail", 30) == 1
    assert p.where["old"] == "trash" and p.where["new"] == "quarantine"
    statuses = {r["message_id"]: r["status"] for r in db.decisions()}
    assert statuses == {"old": "trashed", "new": "quarantined"}


def test_purge_skips_messages_moved_elsewhere(db, cfg):
    p = FakeProvider("gmail", [make_msg("a")])
    run_mailbox(p, db, ScriptedClassifier(), cfg.mailboxes[0], cfg)
    _age(db, "a", 31)
    p.where["a"] = "archive"
    assert purge(p, db, "gmail", 30) == 0
    assert ("trash", "a") not in p.calls
