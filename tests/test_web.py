from fastapi.testclient import TestClient

from mailcleaner import auth, migrate
from mailcleaner.models import Verdict
from mailcleaner.providers.fake import FakeProvider
from mailcleaner.service import VERSION, Service
from mailcleaner.vault import SecretStore, app_password_key
from mailcleaner.web import app as webapp

from .conftest import ScriptedClassifier, make_msg

LOCAL = ("127.0.0.1", 5000)
LAN = ("192.168.1.50", 5000)


def build(db, tmp_path, password="pw123456", msgs=None):
    vault = SecretStore(tmp_path / "s.bin", use_dpapi=False)
    vault.set("session_key", auth.new_session_key())
    if password:
        vault.set(migrate.PASSWORD_KEY, auth.hash_password(password))
    db.add_mailbox(name="gmail", kind="gmail_imap", address="me@gmail.com", dry_run=False)
    vault.set(app_password_key("gmail"), "pw")
    provider = FakeProvider("gmail", msgs or [make_msg("a", subject="Big Sale"),
                                              make_msg("b", sender="x@code.com", subject="Your code")])
    clf = ScriptedClassifier({"b": Verdict("code", 0.99, "otp")})
    svc = Service(db, vault, classifier=clf, provider_factory=lambda c, m, v: provider)
    return svc, provider, vault


def client_for(svc, addr=LOCAL):
    return TestClient(webapp.create_app(svc), client=addr, base_url="http://mc.local")


def signed_in(svc, addr=LAN):
    c = client_for(svc, addr)
    assert c.post("/api/login", json={"password": "pw123456"}).status_code == 200
    return c


def test_setup_required_when_no_password(db, tmp_path):
    svc, *_ = build(db, tmp_path, password=None)
    c = client_for(svc)
    assert c.get("/").status_code == 200
    s = c.get("/api/session").json()
    assert s == {"authenticated": False, "password_set": False, "local": True, "version": VERSION}
    assert c.get("/api/status").status_code == 401


def test_setup_only_from_localhost(db, tmp_path):
    svc, *_ = build(db, tmp_path, password=None)
    assert client_for(svc, LAN).post("/api/setup/password", json={"password": "abcdef"}).status_code == 403
    c = client_for(svc, LOCAL)
    assert c.post("/api/setup/password", json={"password": "abc"}).status_code == 400
    assert c.post("/api/setup/password", json={"password": "abcdef"}).status_code == 200
    assert c.get("/api/status").status_code == 200  # cookie set
    assert c.post("/api/setup/password", json={"password": "zzzzzz"}).status_code == 409


def test_login_and_session(db, tmp_path):
    svc, *_ = build(db, tmp_path)
    c = client_for(svc, LAN)
    assert c.post("/api/login", json={"password": "wrong"}).status_code == 401
    assert c.post("/api/login", json={"password": "pw123456"}).status_code == 200
    assert c.get("/api/status").json()["state"] == "running"
    c.post("/api/logout")
    assert c.get("/api/status").status_code == 401


def test_cross_site_post_blocked(db, tmp_path):
    svc, *_ = build(db, tmp_path)
    c = signed_in(svc)
    r = c.post("/api/allowlist", json={"pattern": "evil.com"}, headers={"origin": "http://evil.example"})
    assert r.status_code == 403


def test_messages_views_and_actions(db, tmp_path):
    svc, provider, _ = build(db, tmp_path)
    svc.run_all()
    c = signed_in(svc)
    q = c.get("/api/messages", params={"view": "quarantine"}).json()["rows"]
    assert [r["subject"] for r in q] == ["Big Sale"] and q[0]["trash_in_days"] == 30
    assert len(c.get("/api/messages", params={"view": "activity", "q": "code"}).json()["rows"]) == 1
    r = c.post(f"/api/messages/{q[0]['id']}/keep-domain")
    assert r.json()["status"] == "rescued" and provider.where["a"] == "inbox"
    assert db.is_allowed("other@shop.com")


def test_release_all(db, tmp_path):
    svc, provider, _ = build(db, tmp_path, msgs=[make_msg("a"), make_msg("c")])
    svc.run_all()
    c = signed_in(svc)
    assert c.post("/api/quarantine/release-all", json={}).json() == {"released": 2, "failed": 0}
    assert set(provider.where.values()) == {"inbox"}


def test_rule_create_via_api(db, tmp_path):
    svc, *_ = build(db, tmp_path)
    c = signed_in(svc)
    assert c.post("/api/rules", json={"name": "x", "match": {}, "actions": [{"type": "star"}]}).status_code == 400
    assert c.post("/api/rules", json={"match": {"category": "bill"},
                                      "actions": [{"type": "move", "folder": "Inbox"}]}).status_code == 400
    assert c.post("/api/types", json={"name": "Rental", "description": "about my rental"}).status_code == 200
    body = {"name": "Bills", "match": {"category": "bill"}, "timing": "read",
            "actions": [{"type": "move", "folder": "Bills"}, {"type": "notify"}]}
    data = c.post("/api/rules", json=body).json()
    assert [r["name"] for r in data["rules"]] == ["Ads go to Quarantine", "Bills"]
    assert data["custom_types"] == {"rental": "about my rental"}
    ads = data["rules"][0]
    data = c.post("/api/rules", json={**ads, "actions": [{"type": "star"}]}).json()  # can't rewrite built-in
    assert data["rules"][0]["actions"] == [{"type": "quarantine"}]
    data = c.post(f"/api/rules/{ads['id']}/toggle", json={"enabled": False}).json()
    assert data["rules"][0]["enabled"] is False


def test_add_gmail_mailbox_tests_login(db, tmp_path, monkeypatch):
    svc, *_ = build(db, tmp_path)
    c = signed_in(svc)
    tried = []

    def fake_test(addr, pw, *a):
        tried.append((addr, pw))
        if pw != "abcdabcdabcdabcd":
            raise RuntimeError("Invalid credentials")
        return "[Gmail]/Trash"

    monkeypatch.setattr(webapp, "test_gmail_imap", fake_test)
    bad = c.post("/api/mailboxes", json={"kind": "gmail_imap", "address": "two@gmail.com",
                                         "app_password": "zzzz zzzz zzzz zzzz"})
    assert bad.status_code == 400 and "Invalid credentials" in bad.json()["detail"]
    ok = c.post("/api/mailboxes", json={"kind": "gmail_imap", "address": "two@gmail.com",
                                        "app_password": "abcd abcd abcd abcd"})
    assert ok.json()["name"] == "gmail-2"
    m = db.mailbox("gmail-2")
    assert m["dry_run"] is True and svc.vault.get(app_password_key("gmail-2")) == "abcdabcdabcdabcd"


def test_settings_roundtrip(db, tmp_path, monkeypatch):
    svc, *_ = build(db, tmp_path)
    c = signed_in(svc)
    s = c.put("/api/settings", json={"threshold": 5, "poll_minutes": 15, "report_time": "08:30", "use_gpu": False,
                                     "discord_webhook": "https://discord.com/api/webhooks/1/abc"}).json()
    assert s["threshold"] == "0.99" and s["poll_minutes"] == "15" and s["use_gpu"] is False and s["discord_set"]
    assert c.put("/api/settings", json={"discord_webhook": "https://evil.com/x"}).status_code == 400
    assert c.put("/api/settings", json={"report_time": "9am"}).status_code == 400
    r = c.post("/api/settings/password", json={"current": "pw123456", "new": "newpass1"})
    assert r.status_code == 200 and c.get("/api/status").status_code == 200
    assert client_for(svc, LAN).post("/api/login", json={"password": "newpass1"}).status_code == 200


def test_pages_static_assets(db, tmp_path):
    svc, *_ = build(db, tmp_path)
    c = client_for(svc)
    for path in ("/static/app.js", "/static/app.css"):
        assert c.get(path).status_code == 200, path


def test_remembered_session_is_long_lived_lax_and_renews(db, tmp_path):
    import time as _time
    from mailcleaner.web.app import COOKIE, REMEMBER_DAYS
    svc, _, vault = build(db, tmp_path)
    c = client_for(svc, LAN)
    r = c.post("/api/login", json={"password": "pw123456", "remember": True})
    header = r.headers["set-cookie"].lower()
    assert "samesite=lax" in header and "httponly" in header and f"max-age={REMEMBER_DAYS * 86400}" in header
    # A session issued 10 days ago (390 days left) is renewed on the next visit...
    old = auth.make_session(vault.get("session_key"), REMEMBER_DAYS - 10)
    c.cookies.clear()
    r = c.get("/api/status", headers={"cookie": f"{COOKIE}={old}"})
    assert r.status_code == 200 and "set-cookie" in r.headers
    left = auth.session_expires(vault.get("session_key"), r.cookies.get(COOKIE)) - _time.time()
    assert left > (REMEMBER_DAYS - 1) * 86400
    # ...a fresh one isn't re-sent on every request,
    fresh = r.cookies.get(COOKIE)
    assert "set-cookie" not in c.get("/api/status", headers={"cookie": f"{COOKIE}={fresh}"}).headers
    # and a short "don't keep me signed in" session is never stretched.
    c2 = client_for(svc, LAN)
    r = c2.post("/api/login", json={"password": "pw123456", "remember": False})
    assert "max-age" not in r.headers["set-cookie"].lower()
    assert "set-cookie" not in c2.get("/api/status").headers


def test_password_change_still_signs_out_old_sessions(db, tmp_path):
    svc, _, vault = build(db, tmp_path)
    c = signed_in(svc)
    other = signed_in(svc)
    assert c.post("/api/settings/password", json={"current": "pw123456", "new": "newpass99"}).status_code == 200
    assert c.get("/api/status").status_code == 200
    assert other.get("/api/status").status_code == 401
