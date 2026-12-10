from mailcleaner import logview

from .test_web import build, signed_in

SAMPLE = """2026-12-05 20:40:01,100 INFO mailcleaner.service: Check started for gmail
2026-12-05 20:40:02,200 WARNING mailcleaner.classifier: Ollama call failed for 188 ('Big sale'): Read timed out.
2026-12-05 20:40:03,300 ERROR mailcleaner.engine: Mailbox check failed
Traceback (most recent call last):
  File "x.py", line 1, in <module>
RuntimeError: boom
2026-12-05 20:40:04,400 INFO mailcleaner.service: Check finished for gmail
"""


def write_log(tmp_path, text=SAMPLE):
    d = tmp_path / "logs"
    d.mkdir(exist_ok=True)
    (d / "mailcleaner.log").write_text(text, encoding="utf-8")
    return d


def test_parses_levels_and_joins_tracebacks(tmp_path):
    out = logview.tail(write_log(tmp_path))
    e = out["entries"]
    assert [x["level"] for x in e] == ["INFO", "WARNING", "ERROR", "INFO"]
    assert e[1]["source"] == "classifier"
    assert e[1]["time"] == "2026-12-05 20:40:02"
    assert "RuntimeError: boom" in e[2]["message"]


def test_problems_only_and_line_cap(tmp_path):
    d = write_log(tmp_path)
    assert [x["level"] for x in logview.tail(d, problems_only=True)["entries"]] == ["WARNING", "ERROR"]
    assert len(logview.tail(d, lines=2)["entries"]) == 2
    assert logview.tail(d, lines=2)["entries"][-1]["message"] == "Check finished for gmail"  # newest kept


def test_missing_file_is_not_an_error(tmp_path):
    out = logview.tail(tmp_path / "nope")
    assert out["exists"] is False and out["entries"] == []


def test_big_file_reads_only_the_end(tmp_path):
    line = "2026-12-05 20:40:01,100 INFO mailcleaner.service: " + "x" * 200 + "\n"
    d = write_log(tmp_path, line * 5000 + "2026-12-05 21:00:00,000 ERROR mailcleaner.engine: last one\n")
    out = logview.tail(d, lines=50)
    assert len(out["entries"]) == 50
    assert out["entries"][-1]["message"] == "last one"
    assert all(e["time"] for e in out["entries"])  # no half line at the top


def test_logs_api_needs_sign_in_and_downloads(db, tmp_path):
    from fastapi.testclient import TestClient
    from mailcleaner.web import app as webapp
    d = write_log(tmp_path)
    svc, *_ = build(db, tmp_path)
    anon = TestClient(webapp.create_app(svc, log_dir=d), client=("192.168.1.50", 5000), base_url="http://mc.local")
    assert anon.get("/api/logs").status_code == 401
    assert anon.get("/api/logs/download").status_code == 401
    c = signed_in(svc)
    c.app = webapp.create_app(svc, log_dir=d)  # same cookie, app pointed at the test log
    c = TestClient(c.app, client=("192.168.1.50", 5000), base_url="http://mc.local", cookies=c.cookies)
    r = c.get("/api/logs", params={"problems": "true"})
    assert r.status_code == 200
    assert [x["level"] for x in r.json()["entries"]] == ["WARNING", "ERROR"]
    dl = c.get("/api/logs/download")
    assert dl.status_code == 200
    assert "Check finished" in dl.text
    assert "attachment" in dl.headers["content-disposition"]


def test_download_when_no_log_yet(db, tmp_path):
    from fastapi.testclient import TestClient
    from mailcleaner.web import app as webapp
    svc, *_ = build(db, tmp_path)
    c = signed_in(svc)
    c = TestClient(webapp.create_app(svc, log_dir=tmp_path / "empty"), client=("192.168.1.50", 5000),
                   base_url="http://mc.local", cookies=c.cookies)
    assert c.get("/api/logs/download").status_code == 404
