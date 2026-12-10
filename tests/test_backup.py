import json

import pytest

from mailcleaner import about, backup
from mailcleaner.db import Database
from mailcleaner.service import VERSION

from .test_web import build, signed_in


def fresh(tmp_path, name):
    d = Database(tmp_path / name)
    d.init()
    return d


def setup_source(db):
    db.set_setting("threshold", "0.9")
    db.set_setting("paused", "1")  # machine state: must not travel
    db.save_custom_type("rental", "Emails about my rental property")
    db.add_allow("mom@family.net", "address", "manual")
    db.save_rule({"name": "Bills", "match": {"category": "bill"}, "timing": "read",
                  "actions": [{"type": "move", "folder": "Bills"}]})
    ads = next(r for r in db.rules() if r.get("builtin") == "ads")
    db.save_rule({**ads, "enabled": False})
    db.reorder_rules([r["id"] for r in reversed(db.rules())])  # Bills first, then ads
    db.add_mailbox(name="gmail", kind="gmail_imap", address="me@gmail.com", dry_run=False)


def test_export_has_no_secrets_or_machine_state(tmp_path):
    db = fresh(tmp_path, "a.db"); setup_source(db)
    data = backup.export(db, "1.0.0")
    text = json.dumps(data)
    assert data["app"] == "Mail Cleaner" and data["format"] == 1
    assert "paused" not in data["settings"] and "seen_version" not in data["settings"]
    assert data["settings"]["threshold"] == "0.9"
    assert [r["name"] for r in data["rules"]] == ["Bills", "Ads go to Quarantine"]
    assert "password" not in text.lower() and "token" not in text.lower()


def test_restore_into_a_fresh_install(tmp_path):
    src = fresh(tmp_path, "a.db"); setup_source(src)
    data = json.loads(json.dumps(backup.export(src, "1.0.0")))  # round-trip through a file
    dst = fresh(tmp_path, "b.db")
    dst.save_rule({"name": "Old filter", "match": {"category": "shipping"}, "actions": [{"type": "star"}]})
    preview = backup.inspect(dst, data)
    assert preview["mailboxes_new"] == ["gmail"] and preview["rules"] == 2 and preview["allow_new"] == 1
    backup.restore(dst, data)
    rules = dst.rules()
    assert [r["name"] for r in rules] == ["Bills", "Ads go to Quarantine"]  # old filter replaced, order kept
    assert next(r for r in rules if r.get("builtin") == "ads")["enabled"] is False
    assert sum(1 for r in rules if r.get("builtin")) == 1  # built-in not duplicated
    assert dst.custom_types() == {"rental": "Emails about my rental property"}
    assert dst.is_allowed("mom@family.net")
    assert dst.get_setting("threshold") == "0.9" and dst.get_setting("paused", "0") == "0"
    assert dst.mailbox("gmail")["dry_run"] == 0


def test_restore_leaves_existing_mailboxes_alone_and_is_repeatable(tmp_path):
    src = fresh(tmp_path, "a.db"); setup_source(src)
    data = backup.export(src, "1.0.0")
    dst = fresh(tmp_path, "b.db")
    dst.add_mailbox(name="gmail", kind="gmail_imap", address="other@gmail.com", dry_run=True)
    backup.restore(dst, data); backup.restore(dst, data)
    assert len(dst.mailboxes()) == 1 and dst.mailbox("gmail")["address"] == "other@gmail.com"
    assert len(dst.rules()) == 2 and len(dst.allowlist()) == 1


@pytest.mark.parametrize("bad, words", [
    ({"hello": 1}, "isn't a Mail Cleaner backup"),
    ({"app": "Mail Cleaner", "format": 99}, "newer Mail Cleaner"),
    ({"app": "Mail Cleaner", "format": 1, "rules": "nope"}, "damaged"),
])
def test_bad_files_get_a_plain_message(tmp_path, bad, words):
    with pytest.raises(backup.BackupError, match=words):
        backup.inspect(fresh(tmp_path, "c.db"), bad)


def test_backup_api_roundtrip_and_auth(db, tmp_path):
    svc, *_ = build(db, tmp_path)
    c = signed_in(svc)
    r = c.get("/api/backup")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert c.post("/api/backup/inspect", json={"nope": 1}).status_code == 400
    assert c.post("/api/backup/inspect", json=data).json()["mailboxes_new"] == []
    assert c.post("/api/backup/restore", json=data).status_code == 200
    from fastapi.testclient import TestClient
    from mailcleaner.web import app as webapp
    anon = TestClient(webapp.create_app(svc), client=("192.168.1.50", 5000), base_url="http://mc.local")
    assert anon.get("/api/backup").status_code == 401
    assert anon.post("/api/backup/restore", json=data).status_code == 401


def test_whats_new_shows_once_for_existing_setups(db, tmp_path):
    svc, *_ = build(db, tmp_path)  # has a mailbox: an existing user updating from 2.2
    c = signed_in(svc)
    a = c.get("/api/about").json()
    assert a["version"] == VERSION and a["show_whats_new"] is True and a["whats_new"][0]["version"] == VERSION
    c.post("/api/about/seen")
    assert c.get("/api/about").json()["show_whats_new"] is False


def test_notes_and_qr():
    assert [n["version"] for n in about.notes_since(None)] == ["1.1.0", "1.0.0"]
    assert [n["version"] for n in about.notes_since("1.0.0")] == ["1.1.0"]
    assert about.notes_since("1.1.0") == []
    assert [n["version"] for n in about.notes_since("2.2.3")] == ["1.1.0"]  # pre-release builds were numbered higher
    assert about.CHANGES[0][0] == VERSION, "add release notes for the new version"
    svg = about.qr_svg("http://192.168.1.20:8765")
    assert svg is None or (svg.startswith("<svg") and 'xmlns="http://www.w3.org/2000/svg"' in svg)


def test_qr_rejects_anything_but_a_dashboard_address(db, tmp_path):
    svc, *_ = build(db, tmp_path)
    c = signed_in(svc)
    assert c.get("/api/about/qr", params={"url": "javascript:alert(1)"}).status_code == 400
    assert c.get("/api/about/qr", params={"url": "http://192.168.1.20:8765"}).status_code in (200, 404)
