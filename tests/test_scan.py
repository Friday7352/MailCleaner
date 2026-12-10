from mailcleaner.models import Verdict
from mailcleaner.providers.fake import FakeProvider
from mailcleaner.service import Service
from mailcleaner.vault import SecretStore, app_password_key

from .conftest import ScriptedClassifier, make_msg

BILL = Verdict("bill", 0.95, "statement")


def svc_for(db, tmp_path, msgs, verdicts=None, dry=False):
    vault = SecretStore(tmp_path / "s.bin", use_dpapi=False)
    db.add_mailbox(name="gmail", kind="gmail_imap", address="me@gmail.com", dry_run=dry)
    vault.set(app_password_key("gmail"), "pw")
    p = FakeProvider("gmail", msgs)
    return Service(db, vault, classifier=ScriptedClassifier(verdicts or {}), provider_factory=lambda c, m, v: p), p


def test_scan_events_stream_and_summary(db, tmp_path):
    db.save_rule({"name": "Bills", "match": {"category": "bill"}, "timing": "read",
                  "actions": [{"type": "move", "folder": "Bills"}]})
    svc, p = svc_for(db, tmp_path, [make_msg("ad", subject="Sale"), make_msg("bill", subject="Statement")], {"bill": BILL})
    svc.run_all()
    st = svc.scan_state(0)
    kinds = [e["kind"] for e in st["events"]]
    assert kinds[0] == "mailbox_start" and kinds[-2:] == ["mailbox_done", "scan_done"]
    emails = {e["subject"]: e for e in st["events"] if e["kind"] == "email"}
    assert emails["Sale"]["outcome"] == "quarantined" and emails["Sale"]["rule"] == "Ads go to Quarantine"
    assert emails["Statement"]["outcome"] == "waiting_read" and "after you read it" in emails["Statement"]["sentence"]
    assert st["scan"]["running"] is False and st["scan"]["totals"]["waiting"] == 1
    assert "2 new emails checked" in st["last_summary"]["sentence"]
    assert svc.scan_state(st["seq"])["events"] == []


def test_scan_events_reset_between_scans(db, tmp_path):
    svc, p = svc_for(db, tmp_path, [make_msg("a")])
    svc.run_all()
    first = svc.scan_state(0)
    p.add(make_msg("b", subject="Second"))
    svc.run_all()
    second = svc.scan_state(first["seq"] - 3)  # a stale cursor from the old scan
    assert {e["scan_id"] for e in second["events"]} == {second["scan"]["id"]}
    assert any(e.get("subject") == "Second" for e in second["events"])


def test_pending_and_rescue_events(db, tmp_path):
    db.save_rule({"name": "Bills", "match": {"category": "bill"}, "timing": "read",
                  "actions": [{"type": "move", "folder": "Bills"}]})
    svc, p = svc_for(db, tmp_path, [make_msg("bill"), make_msg("ad", sender="news@store.com", subject="Promo")],
                     {"bill": BILL})
    svc.run_all()
    p.read.add("bill")
    p.where["ad"] = "inbox"  # the user rescued the ad
    svc.run_all()
    ev = svc.scan_state(0)["events"]
    done = next(e for e in ev if e["kind"] == "pending_done")
    assert done["sentence"] == "You read it, so your “Bills” filter moved it to Bills."
    assert any(e["kind"] == "rescue" and "news@store.com is now kept" in e["sentence"] for e in ev)


def test_decision_stores_rule_and_activity_sentence(db, tmp_path):
    from fastapi.testclient import TestClient
    from mailcleaner import auth, migrate
    from mailcleaner.web.app import create_app
    svc, p = svc_for(db, tmp_path, [make_msg("a")])
    svc.run_all()
    assert db.decision_for("gmail", "a")["rule"] == "Ads go to Quarantine"
    svc.vault.set("session_key", auth.new_session_key())
    svc.vault.set(migrate.PASSWORD_KEY, auth.hash_password("pw123456"))
    c = TestClient(create_app(svc), client=("127.0.0.1", 1), base_url="http://x")
    c.post("/api/login", json={"password": "pw123456"})
    row = c.get("/api/messages").json()["rows"][0]
    assert row["sentence"].startswith("Looks like an ad (very sure, 95%). Moved to Quarantine")
    st = c.get("/api/scan", params={"after": 0}).json()
    assert st["events"] and st["last_summary"]
