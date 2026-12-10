from mailcleaner import rules
from mailcleaner.engine import run_mailbox
from mailcleaner.models import Verdict
from mailcleaner.providers.fake import FakeProvider

from .conftest import ScriptedClassifier, make_msg

BILL = Verdict("bill", 0.95, "statement")


def add_bills_rule(db, timing="read", extra=None):
    return db.save_rule({"name": "Bills", "match": {"category": "bill"}, "timing": timing,
                         "actions": [{"type": "move", "folder": "Bills"}] + (extra or [])})


def test_bill_filed_after_read(db, cfg):
    add_bills_rule(db)
    p = FakeProvider("gmail", [make_msg("b", sender="billing@power.com")])
    clf = ScriptedClassifier({"b": BILL})
    run_mailbox(p, db, clf, cfg.mailboxes[0], cfg)
    assert p.where["b"] == "inbox" and db.pending_count() == 1  # unread: waits
    run_mailbox(p, db, clf, cfg.mailboxes[0], cfg)
    assert p.where["b"] == "inbox"
    p.read.add("b")  # the user opens it
    run_mailbox(p, db, clf, cfg.mailboxes[0], cfg)
    assert p.where["b"] == "folder:Bills" and db.pending_count() == 0
    assert db.decision_for("gmail", "b")["status"] == "filed" and db.decision_for("gmail", "b")["filed"] == "Bills"
    assert db.filter_log()[0]["rule_name"] == "Bills"


def test_first_move_wins_extras_merge(db, cfg):
    db.save_rule({"name": "A", "match": {"sender": "power.com"}, "timing": "now",
                  "actions": [{"type": "move", "folder": "Utilities"}, {"type": "star"}]})
    add_bills_rule(db, timing="now", extra=[{"type": "mark_read"}])
    p = FakeProvider("gmail", [make_msg("b", sender="billing@power.com")])
    run_mailbox(p, db, ScriptedClassifier({"b": BILL}), cfg.mailboxes[0], cfg)
    assert p.where["b"] == "folder:Utilities"
    assert "b" in p.starred and "b" in p.read
    assert [c for c in p.calls if c[0] == "move"] == [("move", "b:Utilities")]


def test_pending_dropped_when_message_left_inbox(db, cfg):
    add_bills_rule(db)
    p = FakeProvider("gmail", [make_msg("b")])
    clf = ScriptedClassifier({"b": BILL})
    run_mailbox(p, db, clf, cfg.mailboxes[0], cfg)
    p.where["b"] = "archive"
    p.read.add("b")
    run_mailbox(p, db, clf, cfg.mailboxes[0], cfg)
    assert db.pending_count() == 0 and not any(c[0] == "move" for c in p.calls)


def test_allowlisted_bill_still_filed_but_ads_not_quarantined(db, cfg):
    db.add_allow("store.com", "domain", "manual")
    add_bills_rule(db, timing="now")
    p = FakeProvider("gmail", [make_msg("bill", sender="a@store.com"), make_msg("ad", sender="b@store.com")])
    run_mailbox(p, db, ScriptedClassifier({"bill": BILL}), cfg.mailboxes[0], cfg)
    assert p.where["bill"] == "folder:Bills" and p.where["ad"] == "inbox"


def test_custom_type_tag_matches(db, cfg):
    db.save_custom_type("rental", "about my rental property or tenants")
    db.save_rule({"name": "Rental", "match": {"tag": "rental"}, "timing": "now",
                  "actions": [{"type": "move", "folder": "Rental"}, {"type": "notify"}]})
    seen = {}

    class TagClassifier:
        def classify(self, msg, custom_types=None):
            seen["types"] = custom_types
            return Verdict("personal", 0.9, "tenant", ["rental"] if msg.id == "t" else [])

    class Note:
        sent = []

        def queue(self, *a):
            self.sent.append(a)

    note = Note()
    p = FakeProvider("gmail", [make_msg("t", sender="tenant@x.com"), make_msg("o", sender="friend@x.com")])
    run_mailbox(p, db, TagClassifier(), cfg.mailboxes[0], cfg, notifier=note)
    assert seen["types"] == {"rental": "about my rental property or tenants"}
    assert p.where["t"] == "folder:Rental" and p.where["o"] == "inbox"
    assert note.sent[0][0] == "gmail" and note.sent[0][3] == "Rental"


def test_dry_run_would_file(db, cfg):
    cfg.mailboxes[0].dry_run = True
    add_bills_rule(db, timing="now")
    p = FakeProvider("gmail", [make_msg("b")])
    counts = run_mailbox(p, db, ScriptedClassifier({"b": BILL}), cfg.mailboxes[0], cfg)
    assert p.calls == [] and counts["would_file"] == 1
    d = db.decision_for("gmail", "b")
    assert d["action"] == "would_file" and d["filed"] == "Bills" and d["status"] is None


def test_low_confidence_bill_not_filed(db, cfg):
    add_bills_rule(db, timing="now")
    p = FakeProvider("gmail", [make_msg("b")])
    run_mailbox(p, db, ScriptedClassifier({"b": Verdict("bill", 0.5, "maybe")}), cfg.mailboxes[0], cfg)
    assert p.where["b"] == "inbox"


def test_empty_match_never_matches():
    rule = {"match": {}, "actions": [{"type": "quarantine"}]}
    assert not rules.matches(rule, make_msg("x"), Verdict("ad", 1.0, ""), "gmail", 0.85)


def test_disabled_ads_rule_stops_quarantine(db, cfg):
    ads = db.rules()[0]
    ads["enabled"] = False
    db.save_rule(ads)
    p = FakeProvider("gmail", [make_msg("a")])
    run_mailbox(p, db, ScriptedClassifier(), cfg.mailboxes[0], cfg)
    assert p.where["a"] == "inbox"


def test_describe_reads_naturally():
    from mailcleaner.rules import describe
    assert describe({"match": {"category": "ad"}, "timing": "now", "actions": [{"type": "quarantine"}]}) == \
        "When an email is an ad, right away: send to Quarantine"
    assert describe({"match": {"category": "bill"}, "timing": "read",
                     "actions": [{"type": "move", "folder": "Bills"}, {"type": "mark_read"}]}) == \
        "When an email is a bill, after it's read: move to Bills, mark as read"
    assert "after 1 day:" in describe({"match": {"tag": "rental"}, "timing": "days", "days": 1, "actions": []})
