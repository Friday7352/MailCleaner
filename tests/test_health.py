from datetime import datetime

from mailcleaner import health

from .test_web import build, signed_in

OK_AI = {"checked": True, "reachable": True, "model": "qwen2.5:7b", "model_ok": True, "models": ["qwen2.5:7b"]}


def box(name="gmail", **kw):
    return {"name": name, "kind": "gmail_imap", "enabled": 1, "dry_run": 0, "error": None, **kw}


def ids(probs):
    return [p["id"] for p in probs]


def test_all_good_has_no_problems():
    assert health.problems(OK_AI, [box()], False, {}) == []


def test_ai_down_and_model_missing():
    down = {**OK_AI, "reachable": False, "model_ok": False}
    assert ids(health.problems(down, [box()], False, {})) == ["ai_down"]  # not also "model missing"
    missing = {**OK_AI, "model_ok": False}
    p = health.problems(missing, [box()], False, {})
    assert ids(p) == ["model_missing"] and "ollama pull qwen2.5:7b" in p[0]["detail"]
    assert p[0]["fix"]["view"] == "settings"


def test_mailbox_errors_say_sign_in_when_it_is_a_sign_in_problem():
    p = health.problems(OK_AI, [box("hotmail", error="Outlook token expired: invalid_grant"),
                                box("gmail", error="Connection reset by peer"),
                                box("old", enabled=0, error="whatever")], False, {})
    assert ids(p) == ["mailbox_error:hotmail", "mailbox_error:gmail"]  # disabled mailbox ignored
    assert p[0]["title"] == "hotmail needs to sign in again" and p[0]["fix"]["label"] == "Sign in again"
    assert p[1]["title"] == "Couldn't check gmail" and p[1]["fix"]["mailbox"] == "gmail"
    assert all(x["level"] == "problem" for x in p)


def test_tips_are_not_problems():
    p = health.problems(OK_AI, [box("hotmail", dry_run=1)], True, {"hotmail": 3})
    assert ids(p) == ["dry_run:hotmail", "paused"]
    assert {x["level"] for x in p} == {"tip"}
    assert "3 emails would have been moved" in p[0]["detail"]


def test_no_mailboxes():
    assert ids(health.problems(OK_AI, [], False, {})) == ["no_mailboxes"]


class FakeOllama:
    def __init__(self, up=True, models=("qwen2.5:7b",), model="qwen2.5:7b"):
        self.up, self.models, self.model, self.calls = up, list(models), model, 0

    def reachable(self):
        self.calls += 1
        return self.up

    def list_models(self):
        return self.models


def test_probe_caches_for_a_minute_and_handles_latest_tag():
    t = [0.0]
    c = FakeOllama(model="llama3.2", models=["llama3.2:latest"])
    probe = health.AIProbe(c, clock=lambda: t[0])
    assert probe.check()["model_ok"] is True
    probe.check(); assert c.calls == 1
    t[0] = 61; probe.check(); assert c.calls == 2
    probe.check(force=True); assert c.calls == 3
    c.up = False
    r = probe.check(force=True)
    assert r["reachable"] is False and r["model_ok"] is False


def test_daily_series_fills_missing_days():
    rows = [{"day": "2026-12-08", "ads": 3, "filed": 1, "checked": 9}]
    s = health.daily_series(rows, 4, today=datetime(2026, 12, 10, 12))
    assert [d["day"] for d in s] == ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10"]
    assert s[1] == {"day": "2026-12-08", "ads": 3, "filed": 1, "checked": 9}
    assert s[0]["ads"] == 0


def test_status_turns_amber_on_a_mailbox_error_and_home_api(db, tmp_path):
    svc, provider, _ = build(db, tmp_path)
    svc.run_all()
    c = signed_in(svc)
    st = c.get("/api/status").json()
    assert st["problem_count"] == 0 and st["state"] == "running"
    home = c.get("/api/home").json()
    assert home["today"]["checked"] == 2 and home["today"]["ads"] == 1
    assert len(home["daily"]) == 14 and home["week"]["ads"] == 1
    assert home["recent"][0]["sentence"]
    run = db.start_run("gmail"); db.finish_run(run, {}, error="IMAP login failed: AUTHENTICATIONFAILED")
    st = c.get("/api/status").json()
    assert st["state"] == "error" and st["problem_count"] == 1
    assert st["problems"][0]["title"] == "gmail needs to sign in again"


def test_installer_network_choice(db, tmp_path):
    from mailcleaner.__main__ import apply_network_choice, bind_host
    assert bind_host(db) == "0.0.0.0"  # default: phone and LAN allowed (what 2.2 did)
    (tmp_path / "allow_network.txt").write_bytes(b"\xef\xbb\xbf0\r\n")
    apply_network_choice(db, tmp_path)
    assert bind_host(db) == "127.0.0.1" and not (tmp_path / "allow_network.txt").exists()
    (tmp_path / "allow_network.txt").write_text("1")
    apply_network_choice(db, tmp_path)
    assert bind_host(db) == "0.0.0.0"


def test_installer_model_choice(db, tmp_path):
    from mailcleaner.__main__ import apply_installer_choices
    (tmp_path / "model.txt").write_text("qwen2.5:14b")
    apply_installer_choices(db, tmp_path)
    assert db.get_setting("model") == "qwen2.5:14b" and not (tmp_path / "model.txt").exists()
    (tmp_path / "model.txt").write_text("hf.co/someone/model-GGUF:Q4_K_M")
    apply_installer_choices(db, tmp_path)
    assert db.get_setting("model") == "hf.co/someone/model-GGUF:Q4_K_M"
    (tmp_path / "model.txt").write_text("bad name; rm -rf")
    apply_installer_choices(db, tmp_path)
    assert db.get_setting("model") == "hf.co/someone/model-GGUF:Q4_K_M"  # rejected, unchanged
    assert not (tmp_path / "model.txt").exists()
