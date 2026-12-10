from datetime import datetime, timezone

from mailcleaner.db import Database
from mailcleaner.models import Message, Verdict


def make_msg(mid="m1", sender="deals@shop.com"):
    return Message(
        id=mid, mailbox="gmail", sender=sender, sender_name="Shop",
        subject="50% off", received_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        body_text="buy now", headers={}, labels=[],
    )


def test_allow_address_and_domain_case_insensitive(tmp_path):
    db = Database(tmp_path / "t.db")
    db.init()
    db.add_allow("Shop.com", "domain", "manual")
    db.add_allow("Friend@Example.org", "address", "manual")
    assert db.is_allowed("deals@mail.SHOP.com")
    assert db.is_allowed("deals@shop.com")
    assert not db.is_allowed("x@notshop.com")
    assert db.is_allowed("friend@example.ORG")
    assert not db.is_allowed("other@example.org")


def test_seen_ignores_error_rows(tmp_path):
    db = Database(tmp_path / "t.db")
    db.init()
    db.record_decision("gmail", make_msg(), None, "error")
    assert not db.seen("gmail", "m1")
    db.record_decision("gmail", make_msg(), Verdict("ad", 0.9, "promo"), "kept")
    assert db.seen("gmail", "m1")


def test_duplicate_decision_upserts(tmp_path):
    db = Database(tmp_path / "t.db")
    db.init()
    db.record_decision("gmail", make_msg(), None, "error")
    db.record_decision("gmail", make_msg(), Verdict("ad", 0.95, "promo"), "quarantined")
    rows = db.decisions(limit=10)
    assert len(rows) == 1
    assert rows[0]["action"] == "quarantined"
    assert rows[0]["status"] == "quarantined"


def test_settings_roundtrip(tmp_path):
    db = Database(tmp_path / "t.db")
    db.init()
    assert db.get_setting("threshold", "0.85") == "0.85"
    db.set_setting("threshold", "0.9")
    assert db.get_setting("threshold", "0.85") == "0.9"
