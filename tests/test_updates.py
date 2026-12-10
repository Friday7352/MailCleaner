import hashlib
import json

import pytest

from mailcleaner import updates

from .test_web import build, signed_in

INSTALLER = b"MZ fake installer bytes" * 1000
SHA = hashlib.sha256(INSTALLER).hexdigest()
DL = "https://github.com/Friday7352/MailCleaner/releases/download/v1.1.0/Mail.Cleaner.Setup.1.1.0.exe"


class Resp:
    def __init__(self, status=200, body=None, content=b"", text=""):
        self.status_code, self._body, self._content, self.text = status, body, content, text

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size=1):
        for i in range(0, len(self._content), chunk_size):
            yield self._content[i:i + chunk_size]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def release(tag="v1.1.0", digest=f"sha256:{SHA}", url=DL, with_sums=False):
    assets = [{"name": "Mail.Cleaner.Setup.1.1.0.exe", "browser_download_url": url, "size": len(INSTALLER),
               "digest": digest}]
    if with_sums:
        assets.append({"name": "SHA256SUMS.txt", "browser_download_url": "https://github.com/x/sums"})
    return {"tag_name": tag, "body": "- New things", "html_url": "https://github.com/r", "assets": assets,
            "published_at": "2026-12-11T00:00:00Z"}


def fake_get(rel, content=INSTALLER, sums=None):
    def get(url, **kw):
        if "api.github.com" in url:
            return Resp(body=rel) if rel is not None else Resp(status=404)
        if url.endswith("/sums"):
            return Resp(text=sums or "")
        return Resp(content=content)
    return get


class Run:
    def __init__(self, code=0):
        self.code, self.calls = code, []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        return type("R", (), {"returncode": self.code, "stdout": "", "stderr": ""})()


def test_versions():
    assert updates.newer("1.1.0", "1.0.0") and updates.newer("1.10.0", "1.9.9")
    assert not updates.newer("1.0.0", "1.0.0") and not updates.newer("0.9", "1.0.0")


def test_check_finds_newer_release_and_checksum(tmp_path):
    u = updates.Updater("1.0.0", tmp_path, get=fake_get(release()))
    info = u.check()
    assert info["available"] and info["latest"] == "1.1.0" and info["sha256"] == SHA and info["url"] == DL
    assert not updates.Updater("1.1.0", tmp_path, get=fake_get(release())).check()["available"]


def test_check_handles_no_releases_and_offline(tmp_path):
    assert "No releases" in updates.Updater("1.0.0", tmp_path, get=fake_get(None)).check()["error"]

    def boom(*a, **k):
        raise OSError("offline")
    info = updates.Updater("1.0.0", tmp_path, get=boom).check()
    assert info["available"] is False and "Couldn't reach GitHub" in info["error"]


def test_install_downloads_verifies_and_starts_the_task(tmp_path):
    run = Run()
    u = updates.Updater("1.0.0", tmp_path, get=fake_get(release()), run=run, platform="win32")
    u.install()
    pending = json.loads((tmp_path / "update" / "pending.json").read_text())
    assert pending["version"] == "1.1.0" and pending["sha256"] == SHA
    assert (tmp_path / "update" / "Mail-Cleaner-Setup-1.1.0.exe").read_bytes() == INSTALLER
    assert run.calls == [["schtasks", "/Run", "/TN", "Mail Cleaner Updater"]]
    assert u.state["stage"] == "installing"


def test_checksum_from_sums_file_when_github_has_no_digest(tmp_path):
    sums = f"{SHA}  Mail.Cleaner.Setup.1.1.0.exe\n"
    u = updates.Updater("1.0.0", tmp_path, get=fake_get(release(digest=None, with_sums=True), sums=sums),
                        run=Run(), platform="win32")
    u.install()
    assert (tmp_path / "update" / "pending.json").exists()


@pytest.mark.parametrize("rel, content, words", [
    (release(), b"tampered", "didn't match its checksum"),
    (release(digest=None), INSTALLER, "no checksum"),
    (release(url="https://evil.example/Mail.Cleaner.Setup.1.1.0.exe"), INSTALLER, "doesn't point to"),
])
def test_install_refuses_anything_unverified(tmp_path, rel, content, words):
    run = Run()
    u = updates.Updater("1.0.0", tmp_path, get=fake_get(rel, content=content), run=run, platform="win32")
    with pytest.raises(updates.UpdateError, match=words):
        u.install()
    assert run.calls == [] and not (tmp_path / "update" / "pending.json").exists()
    assert not list((tmp_path / "update").glob("*.exe")) if (tmp_path / "update").exists() else True


def test_install_explains_when_updater_task_is_missing(tmp_path):
    u = updates.Updater("1.0.0", tmp_path, get=fake_get(release()), run=Run(code=1), platform="win32")
    with pytest.raises(updates.UpdateError, match="Run the new installer once"):
        u.install()


def test_not_on_windows(tmp_path):
    u = updates.Updater("1.0.0", tmp_path, get=fake_get(release()), platform="linux")
    with pytest.raises(updates.UpdateError, match="Windows app"):
        u.install()


def test_update_api_and_home_tip(db, tmp_path):
    svc, *_ = build(db, tmp_path)
    svc.updater = updates.Updater("1.0.0", tmp_path, get=fake_get(release()), platform="linux")
    c = signed_in(svc)
    st = c.post("/api/update/check").json()
    assert st["available"] and st["latest"] == "1.1.0" and st["can_install"] is False
    assert c.post("/api/update/install").status_code == 400  # not Windows: plain message
    assert any(p["id"] == "update" for p in c.get("/api/status").json()["problems"])
    assert c.put("/api/settings", json={"auto_update": True}).status_code == 200
    assert c.get("/api/update").json()["auto_update"] is True
