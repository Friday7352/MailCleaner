from mailcleaner import auth
from mailcleaner.runtime import all_settings, load_config
from mailcleaner.vault import SecretStore, app_password_key


def test_secret_roundtrip_and_file_not_plaintext(tmp_path):
    v = SecretStore(tmp_path / "secrets.bin", use_dpapi=False)
    v.set("mailbox:gmail:app_password", "abcdabcdabcdabcd")
    assert SecretStore(tmp_path / "secrets.bin", use_dpapi=False).get("mailbox:gmail:app_password") == "abcdabcdabcdabcd"
    assert b"abcdabcdabcdabcd" not in (tmp_path / "secrets.bin").read_bytes()
    v.delete("mailbox:gmail:app_password")
    assert v.get("mailbox:gmail:app_password") is None


def test_mailbox_crud(db):
    mid = db.add_mailbox(name="gmail", kind="gmail_imap", address="me@gmail.com", dry_run=True)
    db.update_mailbox(mid, dry_run=False, name="ignored")
    m = db.mailbox("gmail")
    assert m["dry_run"] is False and m["address"] == "me@gmail.com" and m["enabled"] is True
    db.delete_mailbox(mid)
    assert db.mailboxes() == []


def test_load_config_reads_db_and_secrets(db, tmp_path):
    v = SecretStore(tmp_path / "s.bin", use_dpapi=False)
    db.add_mailbox(name="gmail", kind="gmail_imap", address="me@gmail.com", dry_run=False)
    v.set(app_password_key("gmail"), "pw")
    db.set_setting("threshold", "0.9")
    db.set_setting("use_gpu", "0")
    cfg = load_config(db, v)
    mb = cfg.mailbox("gmail")
    assert mb.app_password == "pw" and mb.username == "me@gmail.com" and mb.dry_run is False
    assert cfg.threshold == 0.9 and cfg.use_gpu is False and cfg.model == "qwen2.5:7b"
    assert all_settings(db)["use_gpu"] is False


def test_rule_crud_and_reorder(db):
    rules = db.rules()
    assert rules[0]["builtin"] == "ads" and rules[0]["actions"] == [{"type": "quarantine"}]
    rid = db.save_rule({"name": "Bills", "match": {"category": "bill"}, "timing": "read",
                        "actions": [{"type": "move", "folder": "Bills"}]})
    db.save_rule({"id": rid, "name": "Bills!", "match": {"category": "bill"}, "timing": "read",
                  "actions": [{"type": "move", "folder": "Bills"}, {"type": "star"}]})
    assert db.rule(rid)["name"] == "Bills!" and len(db.rule(rid)["actions"]) == 2
    db.reorder_rules([rid, rules[0]["id"]])
    assert db.rules()[0]["id"] == rid
    db.delete_rule(rules[0]["id"])  # built-in can't be deleted
    assert len(db.rules()) == 2


def test_password_hash_and_session():
    h = auth.hash_password("hunter2")
    assert auth.verify_password("hunter2", h) and not auth.verify_password("nope", h)
    key = auth.new_session_key()
    tok = auth.make_session(key, days=30, now=1000)
    assert auth.check_session(key, tok, now=2000)
    assert not auth.check_session(key, tok, now=1000 + 31 * 86400)
    assert not auth.check_session(key, tok[:-1] + ("0" if tok[-1] != "0" else "1"), now=2000)
