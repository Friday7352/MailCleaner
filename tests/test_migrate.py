import sqlite3

from mailcleaner import auth
from mailcleaner.db import Database
from mailcleaner.migrate import import_v1, run_marker_import
from mailcleaner.vault import SecretStore, app_password_key, token_cache_key

V1_TOML = '''
model = "llama3.1:8b"
threshold = 0.9
[dashboard]
password = "letmein"
port = 8765
[[mailbox]]
name = "gmail"
kind = "gmail_imap"
dry_run = true
username = "me@gmail.com"
app_password = "abcd efgh ijkl mnop"
[[mailbox]]
name = "hotmail"
kind = "outlook"
dry_run = true
client_id = "cid-123"
'''

V1_SCHEMA = """
CREATE TABLE decisions (id INTEGER PRIMARY KEY, mailbox TEXT NOT NULL, message_id TEXT NOT NULL,
 sender TEXT, sender_name TEXT, subject TEXT, received_at TEXT, category TEXT, confidence REAL, reason TEXT,
 action TEXT NOT NULL, status TEXT, created_at TEXT NOT NULL, acted_at TEXT, UNIQUE(mailbox, message_id));
CREATE TABLE runs (id INTEGER PRIMARY KEY, mailbox TEXT, started_at TEXT, finished_at TEXT,
 seen INTEGER DEFAULT 0, quarantined INTEGER DEFAULT 0, would_quarantine INTEGER DEFAULT 0,
 kept INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0, errors INTEGER DEFAULT 0,
 rescued INTEGER DEFAULT 0, purged INTEGER DEFAULT 0, error TEXT);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO decisions (mailbox, message_id, sender, subject, action, created_at)
 VALUES ('gmail', 'm1', 'x@shop.com', 'Sale', 'would_quarantine', '2026-12-05T10:00:00+00:00');
INSERT INTO settings VALUES ('dry_run:gmail', '0');
"""


def make_v1(tmp_path):
    folder = tmp_path / "v1"
    (folder / "data" / "tokens").mkdir(parents=True)
    (folder / "config.toml").write_text(V1_TOML)
    (folder / "data" / "tokens" / "hotmail.json").write_text('{"AccessToken": {}}')
    with sqlite3.connect(folder / "data" / "mailcleaner.db") as c:
        c.executescript(V1_SCHEMA)
    return folder


def fresh(tmp_path):
    db = Database(tmp_path / "v2" / "mailcleaner.db")
    db.init()
    return db, SecretStore(tmp_path / "v2" / "secrets.bin", use_dpapi=False)


def test_import_v1_full(tmp_path):
    folder = make_v1(tmp_path)
    db, vault = fresh(tmp_path)
    summary = import_v1(folder, db, vault)
    assert summary["history"] and summary["password"] and summary["mailboxes"] == ["gmail", "hotmail"]
    gm, hm = db.mailbox("gmail"), db.mailbox("hotmail")
    assert gm["dry_run"] is False  # v1 dashboard toggle wins over config.toml
    assert hm["dry_run"] is True and hm["client_id"] == "cid-123"
    assert vault.get(app_password_key("gmail")) == "abcdefghijklmnop"
    assert vault.get(token_cache_key("hotmail")) == '{"AccessToken": {}}'
    assert auth.verify_password("letmein", vault.get("dashboard_password_hash"))
    assert db.get_setting("model") == "llama3.1:8b" and db.get_setting("threshold") == "0.9"


def test_v1_database_migrates(tmp_path):
    folder = make_v1(tmp_path)
    db, vault = fresh(tmp_path)
    import_v1(folder, db, vault)
    rows = db.decisions()
    assert rows[0]["subject"] == "Sale" and "tags" in rows[0] and "filed" in rows[0]
    assert db.rules()[0]["builtin"] == "ads"


def test_import_is_idempotent(tmp_path):
    folder = make_v1(tmp_path)
    db, vault = fresh(tmp_path)
    import_v1(folder, db, vault)
    db.update_mailbox(db.mailbox("hotmail")["id"], dry_run=False)
    import_v1(folder, db, vault)
    assert len(db.mailboxes()) == 2 and db.mailbox("hotmail")["dry_run"] is False
    assert len(db.decisions()) == 1


def test_marker_import_removes_marker(tmp_path):
    folder = make_v1(tmp_path)
    db, vault = fresh(tmp_path)
    marker = tmp_path / "import_from.txt"
    marker.write_text(f'"{folder}"\n')
    assert run_marker_import(db, vault, marker)["mailboxes"] == ["gmail", "hotmail"]
    assert not marker.exists()


def test_marker_with_bom_from_powershell(tmp_path):
    folder = make_v1(tmp_path)
    db, vault = fresh(tmp_path)
    marker = tmp_path / "import_from.txt"
    marker.write_bytes(b"\xef\xbb\xbf" + str(folder).encode() + b"\r\n")  # what PS 5.1 Set-Content -Encoding UTF8 writes
    assert run_marker_import(db, vault, marker)["mailboxes"] == ["gmail", "hotmail"]


def test_marker_skipped_when_already_set_up(tmp_path):
    folder = make_v1(tmp_path)
    db, vault = fresh(tmp_path)
    db.add_mailbox(name="gmail", kind="gmail_imap", address="me@gmail.com")
    marker = tmp_path / "import_from.txt"
    marker.write_text(str(folder))
    assert run_marker_import(db, vault, marker) == {"skipped": True}
    assert not marker.exists() and len(db.mailboxes()) == 1
