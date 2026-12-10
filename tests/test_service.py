from datetime import datetime, timedelta

from mailcleaner.models import Verdict
from mailcleaner.providers.fake import FakeProvider
from mailcleaner.service import Service
from mailcleaner.vault import SecretStore, app_password_key

from .conftest import ScriptedClassifier, make_msg


class CountingClassifier(ScriptedClassifier):
    use_gpu = True
    model = "m"
    unloads = 0

    def unload(self):
        self.unloads += 1
        return True


def make_service(db, tmp_path, msgs=None, **kw):
    vault = SecretStore(tmp_path / "s.bin", use_dpapi=False)
    db.add_mailbox(name="gmail", kind="gmail_imap", address="me@gmail.com", dry_run=False)
    vault.set(app_password_key("gmail"), "pw")
    provider = FakeProvider("gmail", msgs or [make_msg("a")])
    clf = CountingClassifier()
    svc = Service(db, vault, classifier=clf, provider_factory=lambda c, m, v: provider, **kw)
    return svc, provider, clf


def test_paused_does_nothing(db, tmp_path):
    svc, p, clf = make_service(db, tmp_path)
    svc.pause()
    svc.run_all()
    assert clf.calls == [] and svc.status()["state"] == "paused"
    svc.resume()
    svc.run_all()
    assert p.where["a"] == "quarantine"


def test_status_states(db, tmp_path):
    svc, p, clf = make_service(db, tmp_path)
    assert svc.status()["state"] == "running"
    svc.set_gpu(False)
    assert svc.status()["state"] == "cpu" and clf.use_gpu is False and clf.unloads == 1
    svc.set_gpu(True)
    run = db.start_run("gmail")
    db.finish_run(run, {}, "Can't connect: bad password")
    st = svc.status()
    assert st["state"] == "error" and st["mailboxes"][0]["error"].startswith("Can't connect")


def test_unload_after_check(db, tmp_path):
    svc, p, clf = make_service(db, tmp_path)
    db.set_setting("unload_after_check", "1")
    svc.run_all()
    assert clf.unloads == 1


def test_weekly_report_triggered_once(db, tmp_path):
    sent = []

    class SMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): pass
        def login(self, u, p): pass
        def send_message(self, msg, **k): sent.append(msg)

    svc, p, clf = make_service(db, tmp_path, smtp_factory=SMTP)
    sunday = datetime(2026, 12, 6, 9, 0).astimezone()
    db.set_setting("report_armed_at", (sunday - timedelta(days=2)).isoformat())
    assert svc.maybe_send_report(sunday + timedelta(minutes=5)) == "sent"
    assert svc.maybe_send_report(sunday + timedelta(minutes=20)) is None
    assert len(sent) == 1


def test_release_all_and_apply_preview(db, tmp_path):
    svc, p, clf = make_service(db, tmp_path, msgs=[make_msg("a"), make_msg("b")])
    svc.run_all()
    assert svc.release_all() == {"released": 2, "failed": 0}
    assert p.where == {"a": "inbox", "b": "inbox"}
    db.update_mailbox(db.mailbox("gmail")["id"], dry_run=True)
    p.add(make_msg("c"))
    svc.run_all()
    assert p.where["c"] == "inbox"
    assert svc.apply_preview("gmail") == {"moved": 1} and p.where["c"] == "quarantine"


def test_model_check_reports_results(db, tmp_path):
    svc, p, clf = make_service(db, tmp_path)
    clf.verdicts = {"Ad": Verdict("ad", 0.97, "sale"), "One-time code": Verdict("code", 1.0, "otp"),
                    "Shipping update": Verdict("shipping", 0.9, "ship"), "Personal": Verdict("personal", 1, "x")}
    res = svc.test_model()
    assert [r["ok"] for r in res] == [True, True, True, True]
