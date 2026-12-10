from datetime import datetime, timedelta, timezone

from mailcleaner import report
from mailcleaner.notify import Notifier
from mailcleaner.vault import SecretStore, app_password_key

from .conftest import make_msg
from mailcleaner.models import Verdict


class Resp:
    status_code = 204


def test_batches_over_ten():
    posts = []
    n = Notifier(lambda: "https://discord/webhook", post=lambda url, json, timeout: posts.append(json) or Resp(),
                 sleep=lambda s: None)
    for i in range(14):
        n.queue("gmail", f"s{i}@x.com", f"Subject {i}", "Bills")
    assert n.flush() == 11
    assert len(posts) == 11 and "4 more filtered emails" in posts[-1]["content"]
    assert posts[0]["allowed_mentions"] == {"parse": []}
    assert n.flush() == 0


def test_no_url_sends_nothing():
    posts = []
    n = Notifier(lambda: "", post=lambda *a, **k: posts.append(1), sleep=lambda s: None)
    n.queue("gmail", "a", "b", "c")
    assert n.flush() == 0 and posts == []


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout):
        assert (host, port) == ("smtp.gmail.com", 587)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        self.tls = True

    def login(self, user, pw):
        assert pw == "apppw"

    def send_message(self, msg, from_addr, to_addrs):
        assert self.tls and to_addrs == [from_addr]
        FakeSMTP.sent.append(msg)


def setup(db, tmp_path):
    vault = SecretStore(tmp_path / "s.bin", use_dpapi=False)
    db.add_mailbox(name="gmail", kind="gmail_imap", address="me@gmail.com", dry_run=False)
    vault.set(app_password_key("gmail"), "apppw")
    return vault


def test_report_content(db, tmp_path):
    vault = setup(db, tmp_path)
    db.record_decision("gmail", make_msg("a", sender="deals@shop.com"), Verdict("ad", 0.9, "x"), "quarantined")
    db.log_filter("gmail", "b", "bill@power.com", "Your bill", "Bills", "move", "Bills")
    db.add_allow("news@store.com", "address", "rescue", reviewed=False)
    now = datetime.now(timezone.utc)
    subject, body, text = report.build_report(db, now - timedelta(days=7), now + timedelta(minutes=1), {"paused": False})
    assert subject == "Mail Cleaner weekly report: 1 ads quarantined"
    assert "deals@shop.com: 1" in text and "Bills (gmail): 1" in text and "news@store.com" in text
    assert "<table" in body
    FakeSMTP.sent.clear()
    assert report.send_report(db, vault, {}, smtp_factory=FakeSMTP) is None
    assert FakeSMTP.sent[0]["To"] == "me@gmail.com" and db.get_setting("last_report_at")


def test_missed_report_sent_once(db, tmp_path):
    setup(db, tmp_path)
    db.set_setting("report_day", "6")
    db.set_setting("report_time", "09:00")
    sunday = datetime(2026, 12, 6, 9, 0).astimezone()
    db.set_setting("report_armed_at", (sunday - timedelta(days=3)).isoformat())
    monday = sunday + timedelta(days=1)  # server was off over the Sunday slot
    assert report.due(db, monday)
    db.set_setting("last_report_at", monday.isoformat())
    assert not report.due(db, monday + timedelta(hours=5))
    assert report.due(db, sunday + timedelta(days=7, minutes=1))


def test_first_start_does_not_send_immediately(db, tmp_path):
    setup(db, tmp_path)
    assert not report.due(db)


def test_no_gmail_imap_gives_reason(db, tmp_path):
    vault = SecretStore(tmp_path / "s.bin", use_dpapi=False)
    db.add_mailbox(name="hotmail", kind="outlook", client_id="x")
    assert "Gmail" in report.send_report(db, vault, {})
