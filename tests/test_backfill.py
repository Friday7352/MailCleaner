import pytest

from mailcleaner.models import Verdict
from mailcleaner.providers.fake import FakeProvider
from mailcleaner.service import Service
from mailcleaner.vault import SecretStore, app_password_key

from .conftest import ScriptedClassifier, make_msg

BILL = Verdict("bill", 0.95, "statement")


def setup(db, tmp_path, msgs, verdicts=None, clf=None):
    vault = SecretStore(tmp_path / "s.bin", use_dpapi=False)
    db.add_mailbox(name="gmail", kind="gmail_imap", address="me@gmail.com", dry_run=False)
    vault.set(app_password_key("gmail"), "pw")
    p = FakeProvider("gmail", msgs)
    clf = clf or ScriptedClassifier(verdicts or {}, default=Verdict("personal", 0.9, "x"))
    return Service(db, vault, classifier=clf, provider_factory=lambda c, m, v: p), p, clf


def sender_rule(db):
    return db.save_rule({"name": "ShopMart", "match": {"sender": "shopmart.com"}, "timing": "now",
                         "actions": [{"type": "quarantine"}]})


def test_sender_rule_needs_no_ai(db, tmp_path):
    svc, p, clf = setup(db, tmp_path, [make_msg("a", sender="deals@shopmart.com"), make_msg("b", sender="x@y.com")])
    job = svc.start_backfill(sender_rule(db), wait=True)
    assert job.state == "ready" and clf.calls == []
    assert [i["id"] for i in job.items] == ["a"] and job.items[0]["summary"] == "Quarantine"


def test_type_rule_uses_stored_verdict_and_classifies_rest(db, tmp_path):
    rid = db.save_rule({"name": "Bills", "match": {"category": "bill"}, "timing": "now",
                        "actions": [{"type": "move", "folder": "Bills"}, {"type": "star"}]})
    svc, p, clf = setup(db, tmp_path, [make_msg("old"), make_msg("seen")], {"old": BILL})
    db.record_decision("gmail", make_msg("seen"), BILL, "kept")
    job = svc.start_backfill(rid, wait=True)
    assert clf.calls == ["old"]  # "seen" reused its stored verdict
    assert sorted(i["id"] for i in job.items) == ["old", "seen"]
    assert job.items[0]["summary"] == "Move to Bills, star"
    assert any("checked 1 older email" in n for n in job.notes)


def test_read_timing_splits_now_and_wait(db, tmp_path):
    rid = db.save_rule({"name": "Bills", "match": {"category": "bill"}, "timing": "read",
                        "actions": [{"type": "move", "folder": "Bills"}]})
    svc, p, clf = setup(db, tmp_path, [make_msg("r"), make_msg("u")], {"r": BILL, "u": BILL})
    p.read.add("r")
    job = svc.start_backfill(rid, wait=True)
    when = {i["id"]: i["when"] for i in job.items}
    assert when == {"r": "now", "u": "wait"}
    svc.apply_backfill(job.id, wait=True)
    assert p.where["r"] == "folder:Bills" and p.where["u"] == "inbox"
    assert db.pending_count() == 1 and job.result["filed"] == 1 and job.result["waiting"] == 1
    assert "1 waiting until read" in job.progress


def test_exempt_not_quarantined(db, tmp_path):
    db.add_allow("shopmart.com", "domain", "manual")
    svc, p, clf = setup(db, tmp_path, [make_msg("a", sender="deals@shopmart.com")])
    job = svc.start_backfill(sender_rule(db), wait=True)
    assert job.items == []


def test_apply_moves_and_logs(db, tmp_path):
    svc, p, clf = setup(db, tmp_path, [make_msg("a", sender="deals@shopmart.com", subject="Sale")])
    job = svc.start_backfill(sender_rule(db), wait=True)
    svc.apply_backfill(job.id, wait=True)
    assert p.where["a"] == "quarantine" and job.state == "done" and job.result["quarantined"] == 1
    d = db.decision_for("gmail", "a")
    assert d["status"] == "quarantined" and d["rule"] == "ShopMart"
    assert db.filter_log()[0]["rule_name"] == "ShopMart"


def test_apply_refuses_after_rule_changed(db, tmp_path):
    svc, p, clf = setup(db, tmp_path, [make_msg("a", sender="deals@shopmart.com")])
    rid = sender_rule(db)
    job = svc.start_backfill(rid, wait=True)
    rule = db.rule(rid)
    rule["actions"] = [{"type": "star"}]
    db.save_rule(rule)
    svc.apply_backfill(job.id, wait=True)
    assert job.state == "error" and "changed" in job.error and p.where["a"] == "inbox"


def test_apply_continues_past_missing_email(db, tmp_path):
    svc, p, clf = setup(db, tmp_path, [make_msg("a", sender="a@shopmart.com"), make_msg("b", sender="b@shopmart.com")])
    job = svc.start_backfill(sender_rule(db), wait=True)
    real = p.quarantine

    def flaky(mid):
        if mid == "a":
            raise LookupError("That email is gone.")
        real(mid)
    p.quarantine = flaky
    svc.apply_backfill(job.id, wait=True)
    assert job.result["failed"] == 1 and job.result["quarantined"] == 1 and p.where["b"] == "quarantine"
    assert "couldn't be moved" in job.progress


def test_preview_without_ai_reports_skipped(db, tmp_path):
    rid = db.save_rule({"name": "Bills", "match": {"category": "bill"}, "timing": "now",
                        "actions": [{"type": "move", "folder": "Bills"}]})
    svc, p, clf = setup(db, tmp_path, [make_msg("a"), make_msg("b")], clf=ScriptedClassifier(default=None))
    db.record_decision("gmail", make_msg("b"), BILL, "kept")
    job = svc.start_backfill(rid, wait=True)
    assert [i["id"] for i in job.items] == ["b"]
    assert any("couldn't be checked" in n for n in job.notes)


def test_one_job_at_a_time(db, tmp_path):
    svc, p, clf = setup(db, tmp_path, [make_msg("a")])
    rid = sender_rule(db)
    job = svc.start_backfill(rid, wait=True)
    job.state = "scanning"  # pretend it's still running
    job.thread = __import__("threading").current_thread()
    with pytest.raises(RuntimeError):
        svc.start_backfill(rid)


def test_running_job_can_be_found_again(db, tmp_path):
    svc, p, clf = setup(db, tmp_path, [make_msg("a")])
    rid = sender_rule(db)
    job = svc.start_backfill(rid, wait=True)
    job.state = "scanning"
    job.thread = __import__("threading").current_thread()  # still alive
    assert svc.current_job() is job
    with pytest.raises(RuntimeError) as err:
        svc.start_backfill(rid)
    assert getattr(err.value, "job_id", None) == job.id


def test_dead_preview_does_not_block_forever(db, tmp_path):
    svc, p, clf = setup(db, tmp_path, [make_msg("a")])
    rid = sender_rule(db)
    job = svc.start_backfill(rid, wait=True)
    job.state = "scanning"  # thread already finished, but state says running (a crash)
    new = svc.start_backfill(rid, wait=True)
    assert job.state == "error" and "stopped unexpectedly" in job.error
    assert new.state == "ready"


def test_crash_outside_loop_sets_error(db, tmp_path):
    svc, p, clf = setup(db, tmp_path, [make_msg("a")])
    rid = sender_rule(db)

    def boom():
        raise RuntimeError("database locked")
    svc.reload = boom
    job = svc.start_backfill(rid, wait=True)
    assert job.state == "error" and "database locked" in job.error
