import time

from .test_mail_api import setup


def wait_state(c, job_id, states, tries=50):
    for _ in range(tries):
        j = c.get(f"/api/jobs/{job_id}").json()
        if j["state"] in states:
            return j
        time.sleep(0.05)
    raise AssertionError(j)


def test_preview_and_apply_via_api(db, tmp_path):
    c, svc, p = setup(db, tmp_path)
    rid = db.save_rule({"name": "Shop", "match": {"sender": "shop.com"}, "timing": "now",
                        "actions": [{"type": "quarantine"}]})
    j = c.post(f"/api/rules/{rid}/preview").json()
    j = wait_state(c, j["id"], ("ready",))
    assert j["count_now"] == 1 and j["items"][0]["subject"] == "Huge sale"
    c.post(f"/api/jobs/{j['id']}/apply")
    j = wait_state(c, j["id"], ("done",))
    assert j["result"]["quarantined"] == 1 and p.where["ad"] == "quarantine"
    assert c.get("/api/jobs/nope").status_code == 404
    assert c.post(f"/api/jobs/{j['id']}/apply").status_code == 409  # already applied


def test_bulk_partial_failure(db, tmp_path):
    c, svc, p = setup(db, tmp_path)
    r = c.post("/api/mail/gmail/bulk", json={"action": "move", "from": "INBOX", "to": "Deals",
                                            "items": [{"id": "ad", "subject": "Huge sale"}, {"id": "gone", "subject": "Lost"}]})
    body = r.json()
    assert body["done"] == 1 and body["failed"] == 1 and "Lost" in body["errors"][0]
    assert p.where["ad"] == "folder:Deals"
    c.post("/api/mail/gmail/bulk", json={"action": "read", "items": [{"id": "ad"}, {"id": "hi"}]})
    assert {"ad", "hi"} <= p.read
    assert c.post("/api/mail/gmail/bulk", json={"action": "read", "items": []}).status_code == 400


def test_running_preview_reachable_from_api(db, tmp_path):
    c, svc, p = setup(db, tmp_path)
    rid = db.save_rule({"name": "Shop", "match": {"sender": "shop.com"}, "timing": "now",
                        "actions": [{"type": "quarantine"}]})
    j = c.post(f"/api/rules/{rid}/preview").json()
    wait_state(c, j["id"], ("ready",))
    assert c.get("/api/jobs/current").json()["id"] == j["id"]  # most recent preview, even when finished
    svc.jobs[j["id"]].state = "scanning"
    svc.jobs[j["id"]].thread = __import__("threading").current_thread()  # alive
    r = c.post(f"/api/rules/{rid}/preview")
    assert r.status_code == 409 and r.json()["detail"]["job_id"] == j["id"]
