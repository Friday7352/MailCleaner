from mailcleaner.engine import decide, effective_settings, run_mailbox
from mailcleaner.models import Verdict
from mailcleaner.providers.fake import FakeProvider

from .conftest import ScriptedClassifier, make_msg


def test_decide_rules():
    assert decide(Verdict("ad", 0.9, ""), 0.85, dry_run=False) == "quarantined"
    assert decide(Verdict("ad", 0.9, ""), 0.85, dry_run=True) == "would_quarantine"
    assert decide(Verdict("ad", 0.84, ""), 0.85, dry_run=False) == "kept"
    assert decide(Verdict("code", 0.99, ""), 0.85, dry_run=False) == "kept"
    assert decide(None, 0.85, dry_run=False) == "error"


def test_ad_above_threshold_quarantined_live(db, cfg):
    p = FakeProvider("gmail", [make_msg("a")])
    counts = run_mailbox(p, db, ScriptedClassifier(), cfg.mailboxes[0], cfg)
    assert p.where["a"] == "quarantine"
    assert counts["quarantined"] == 1
    assert db.decisions()[0]["status"] == "quarantined"


def test_ad_dry_run_not_moved(db, cfg):
    cfg.mailboxes[0].dry_run = True
    p = FakeProvider("gmail", [make_msg("a")])
    counts = run_mailbox(p, db, ScriptedClassifier(), cfg.mailboxes[0], cfg)
    assert p.where["a"] == "inbox" and p.calls == []
    assert counts["would_quarantine"] == 1
    assert db.decisions()[0]["action"] == "would_quarantine"


def test_dry_run_comes_from_mailbox(db, cfg):
    db.set_setting("dry_run:gmail", "1")  # v1 leftover is ignored; the mailbox row decides
    assert effective_settings(cfg, db, cfg.mailboxes[0])["dry_run"] is False


def test_low_confidence_kept(db, cfg):
    p = FakeProvider("gmail", [make_msg("a")])
    run_mailbox(p, db, ScriptedClassifier(default=Verdict("ad", 0.6, "maybe")), cfg.mailboxes[0], cfg)
    assert p.where["a"] == "inbox"
    assert db.decisions()[0]["action"] == "kept"


def test_allowlisted_classified_but_never_quarantined(db, cfg):
    db.add_allow("shop.com", "domain", "manual")
    p = FakeProvider("gmail", [make_msg("a")])
    clf = ScriptedClassifier()
    run_mailbox(p, db, clf, cfg.mailboxes[0], cfg)
    assert clf.calls == ["a"] and p.where["a"] == "inbox"
    assert db.decisions()[0]["action"] == "allowlisted"


def test_contact_never_quarantined(db, cfg):
    p = FakeProvider("gmail", [make_msg("a", sender="mom@family.net")], sent={"Mom <MOM@family.net>"})
    clf = ScriptedClassifier()
    run_mailbox(p, db, clf, cfg.mailboxes[0], cfg)
    assert p.where["a"] == "inbox"
    assert db.decisions()[0]["action"] == "contact"


def test_display_name_sender_matches_allowlist(db, cfg):
    db.add_allow("deals@shop.com", "address", "manual")
    p = FakeProvider("gmail", [make_msg("a", sender='"Shop Deals" <Deals@Shop.COM>')])
    run_mailbox(p, db, ScriptedClassifier(), cfg.mailboxes[0], cfg)
    assert p.where["a"] == "inbox"


def test_second_run_skips_seen(db, cfg):
    cfg.mailboxes[0].dry_run = True
    p = FakeProvider("gmail", [make_msg("a")])
    clf = ScriptedClassifier()
    run_mailbox(p, db, clf, cfg.mailboxes[0], cfg)
    run_mailbox(p, db, clf, cfg.mailboxes[0], cfg)
    assert clf.calls == ["a"]


def test_backfill_window_then_incremental(db, cfg):
    p = FakeProvider("gmail", [make_msg("old", hours_ago=24 * 29), make_msg("ancient", hours_ago=24 * 40)])
    clf = ScriptedClassifier()
    run_mailbox(p, db, clf, cfg.mailboxes[0], cfg)
    assert clf.calls == ["old"]


def test_ollama_down_all_error_and_retried_next_run(db, cfg):
    p = FakeProvider("gmail", [make_msg("a"), make_msg("b"), make_msg("c")])
    down = ScriptedClassifier(default=None)
    counts = run_mailbox(p, db, down, cfg.mailboxes[0], cfg)
    assert counts["errors"] == 3 and p.calls == []
    assert all(r["action"] == "error" for r in db.decisions())
    up = ScriptedClassifier()
    run_mailbox(p, db, up, cfg.mailboxes[0], cfg)
    assert sorted(up.calls) == ["a", "b", "c"]


def test_many_consecutive_errors_stop_run_early(db, cfg):
    p = FakeProvider("gmail", [make_msg(str(i)) for i in range(10)])
    down = ScriptedClassifier(default=None)
    run_mailbox(p, db, down, cfg.mailboxes[0], cfg)
    assert len(down.calls) == 5
    assert db.runs()[0]["error"]


def test_quarantine_failure_recorded_as_error(db, cfg):
    p = FakeProvider("gmail", [make_msg("a")])

    def boom(mid):
        raise RuntimeError("api down")
    p.quarantine = boom
    run_mailbox(p, db, ScriptedClassifier(), cfg.mailboxes[0], cfg)
    assert db.decisions()[0]["action"] == "error"
