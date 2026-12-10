from fastapi.testclient import TestClient

from mailcleaner import auth, migrate
from mailcleaner.providers.fake import FakeProvider
from mailcleaner.service import Service
from mailcleaner.vault import SecretStore, app_password_key
from mailcleaner.web.app import create_app

from .conftest import ScriptedClassifier, make_msg


def setup(db, tmp_path, login=True):
    vault = SecretStore(tmp_path / "s.bin", use_dpapi=False)
    vault.set("session_key", auth.new_session_key())
    vault.set(migrate.PASSWORD_KEY, auth.hash_password("pw123456"))
    db.add_mailbox(name="gmail", kind="gmail_imap", address="me@gmail.com", dry_run=False)
    vault.set(app_password_key("gmail"), "pw")
    ad = make_msg("ad", sender="deals@shop.com", subject="Huge sale")
    ad.headers["X-Fake-Html"] = '<p>Sale!</p><img src="https://track.example/p.gif"><script>x()</script>'
    p = FakeProvider("gmail", [ad, make_msg("hi", sender="sam@x.com", subject="Dinner?", hours_ago=2)])
    from mailcleaner.models import Verdict
    svc = Service(db, vault, classifier=ScriptedClassifier({"hi": Verdict("personal", 0.95, "friend")}),
                  provider_factory=lambda c, m, v: p)
    c = TestClient(create_app(svc), client=("192.168.1.5", 1), base_url="http://mc")
    if login:
        c.post("/api/login", json={"password": "pw123456"})
    return c, svc, p


def test_folders_and_messages_with_decision(db, tmp_path):
    c, svc, p = setup(db, tmp_path)
    svc.run_all()
    folders = c.get("/api/mail/gmail/folders").json()["folders"]
    assert [f["role"] for f in folders][:2] == ["inbox", "quarantine"]
    q = c.get("/api/mail/gmail/messages", params={"folder": "Quarantine"}).json()["messages"]
    assert q[0]["subject"] == "Huge sale"
    assert q[0]["decision"]["sentence"].startswith("Looks like an ad (very sure, 95%). Moved to Quarantine")
    inbox = c.get("/api/mail/gmail/messages", params={"folder": "INBOX"}).json()["messages"]
    assert inbox[0]["decision"]["sentence"].endswith("No filter applies, so it stays in your inbox.")


def test_open_message_returns_sandboxed_srcdoc(db, tmp_path):
    c, svc, p = setup(db, tmp_path)
    m = c.get("/api/mail/gmail/message", params={"id": "ad"}).json()
    assert "<script" not in m["srcdoc"] and "Sale!" in m["srcdoc"] and m["remote_images"] is True
    assert "img-src data:;" in m["srcdoc"] and m["images"] is False
    m2 = c.get("/api/mail/gmail/message", params={"id": "ad", "images": 1}).json()
    assert "img-src data: https: http:" in m2["srcdoc"]


def test_open_missing_message_404(db, tmp_path):
    c, svc, p = setup(db, tmp_path)
    r = c.get("/api/mail/gmail/message", params={"id": "nope"})
    assert r.status_code == 404 and "gone" in r.json()["detail"]


def test_move_from_quarantine_marks_rescued(db, tmp_path):
    c, svc, p = setup(db, tmp_path)
    svc.run_all()
    r = c.post("/api/mail/gmail/action", json={"id": "ad", "action": "move", "from": "Quarantine", "to": "INBOX"})
    assert r.json()["decision"]["status"] == "rescued" and p.where["ad"] == "inbox"
    c.post("/api/mail/gmail/action", json={"id": "ad", "action": "move", "from": "INBOX", "to": "Deals"})
    assert db.decision_for("gmail", "ad")["status"] == "filed" and db.decision_for("gmail", "ad")["filed"] == "Deals"
    c.post("/api/mail/gmail/action", json={"id": "hi", "action": "quarantine", "from": "INBOX",
                                           "sender": "sam@x.com", "subject": "Dinner?"})
    assert db.decision_for("gmail", "hi")["status"] == "quarantined"
    c.post("/api/mail/gmail/action", json={"id": "hi", "action": "not-junk", "from": "Quarantine"})
    assert p.where["hi"] == "inbox" and db.is_allowed("sam@x.com")
    c.post("/api/mail/gmail/action", json={"id": "hi", "action": "read"})
    assert "hi" in p.read
    c.post("/api/mail/gmail/action", json={"id": "hi", "action": "trash", "from": "INBOX"})
    assert p.where["hi"] == "trash"
    assert c.post("/api/mail/gmail/action", json={"id": "hi", "action": "explode"}).status_code == 400


def test_viewer_actions_require_login(db, tmp_path):
    c, svc, p = setup(db, tmp_path, login=False)
    assert c.get("/api/mail/gmail/folders").status_code == 401
    assert c.post("/api/mail/gmail/action", json={"id": "ad", "action": "trash"}).status_code == 401
    c.post("/api/login", json={"password": "pw123456"})
    assert c.get("/api/mail/nobox/folders").status_code == 404
