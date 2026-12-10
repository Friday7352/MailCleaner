"""In-app updates from GitHub Releases.

1. check(): asks GitHub for the latest release of UPDATE_REPO and compares its version with this one.
2. install(): downloads "Mail Cleaner Setup X.exe" into the data folder, checks its SHA-256 against the one
   GitHub publishes for the file (and the release's SHA256SUMS.txt), writes update\\pending.json and starts the
   "Mail Cleaner Updater" scheduled task. That task was created by the installer to run elevated without a
   UAC prompt (so an update can be started from a phone); it checks the file again, runs the installer
   silently (which stops this app and keeps every setting), then starts Mail Cleaner again.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from . import paths

log = logging.getLogger(__name__)

UPDATE_REPO = "Friday7352/MailCleaner"
TASK_NAME = "Mail Cleaner Updater"
ASSET = re.compile(r"^Mail[ ._-]Cleaner[ ._-]Setup[ ._-](\d+\.\d+\.\d+)\.exe$", re.I)
CHECK_EVERY = 24 * 3600
MAX_SIZE = 200 * 1024 * 1024


def version_key(v: str) -> tuple:
    return tuple(int(p) for p in re.findall(r"\d+", v or "")[:3]) or (0,)


def newer(latest: str, current: str) -> bool:
    return version_key(latest) > version_key(current)


class UpdateError(Exception):
    """Shown to the user as is."""


class Updater:
    def __init__(self, current: str, data_dir: Path | None = None, repo: str = UPDATE_REPO,
                 get=requests.get, run=subprocess.run, platform: str = sys.platform):
        self.current = current
        self.dir = Path(data_dir or paths.data_dir()) / "update"
        self.repo = repo
        self._get = get
        self._run = run
        self.platform = platform
        self.info: dict = {}
        self.state = {"stage": "idle", "message": "", "progress": 0}
        self._lock = threading.Lock()

    # ---- checking --------------------------------------------------------
    def check(self) -> dict:
        """Latest release info: {available, latest, notes, url, size, sha256, published_at, checked_at, error}."""
        info = {"current": self.current, "available": False, "checked_at": _now(), "error": None}
        try:
            r = self._get(f"https://api.github.com/repos/{self.repo}/releases/latest", timeout=15,
                          headers={"Accept": "application/vnd.github+json", "User-Agent": "MailCleaner"})
            if r.status_code == 404:
                info["error"] = "No releases have been published yet."
                self.info = info
                return info
            r.raise_for_status()
            rel = r.json()
        except Exception as e:  # offline, rate-limited, GitHub down
            log.warning("Update check failed: %s", e)
            info["error"] = "Couldn't reach GitHub to check for updates. It will try again later."
            self.info = {**self.info, **{k: v for k, v in info.items() if k != "available"}} if self.info else info
            return self.info
        latest = (rel.get("tag_name") or "").lstrip("vV")
        asset = next((a for a in rel.get("assets") or [] if ASSET.match(a.get("name", ""))), None)
        sums = next((a for a in rel.get("assets") or [] if a.get("name", "").lower() == "sha256sums.txt"), None)
        info.update({
            "latest": latest, "notes": rel.get("body") or "", "published_at": rel.get("published_at"),
            "page": rel.get("html_url"),
        })
        if asset:
            digest = asset.get("digest") or ""
            info.update({"url": asset.get("browser_download_url"), "size": asset.get("size") or 0,
                         "file": asset.get("name"),
                         "sha256": digest.split(":", 1)[1] if digest.startswith("sha256:") else None,
                         "sums_url": sums.get("browser_download_url") if sums else None})
        info["available"] = bool(latest and asset and newer(latest, self.current))
        self.info = info
        return info

    def due(self, last_checked: str | None) -> bool:
        if not last_checked:
            return True
        try:
            then = datetime.fromisoformat(last_checked)
        except ValueError:
            return True
        return (datetime.now(timezone.utc) - then).total_seconds() >= CHECK_EVERY

    # ---- installing ------------------------------------------------------
    def can_install(self) -> tuple[bool, str]:
        if self.platform != "win32":
            return False, "Updating from the dashboard works on the Windows app. Run the new installer instead."
        return True, ""

    def _set(self, stage: str, message: str, progress: int = 0) -> None:
        self.state = {"stage": stage, "message": message, "progress": progress}

    def install(self) -> None:
        """Download, verify and hand over to the updater task. Runs in a background thread; see self.state."""
        if not self._lock.acquire(blocking=False):
            raise UpdateError("An update is already in progress.")
        try:
            ok, why = self.can_install()
            if not ok:
                raise UpdateError(why)
            info = self.info if self.info.get("available") else self.check()
            if not info.get("available"):
                raise UpdateError(info.get("error") or "You already have the latest version.")
            expected = (info.get("sha256") or self._sha_from_sums(info) or "").lower()
            if not re.fullmatch(r"[0-9a-f]{64}", expected):
                raise UpdateError("This release has no checksum, so it can't be verified. Download it from GitHub instead.")
            self.dir.mkdir(parents=True, exist_ok=True)
            target = self.dir / f"Mail-Cleaner-Setup-{info['latest']}.exe"
            self._download(info["url"], target, int(info.get("size") or 0))
            got = _sha256(target)
            if got != expected:
                target.unlink(missing_ok=True)
                raise UpdateError("The download didn't match its checksum, so it was deleted. Try again later.")
            (self.dir / "pending.json").write_text(json.dumps(
                {"installer": str(target), "sha256": got, "version": info["latest"], "from": self.current}))
            self._set("installing", f"Installing {info['latest']}. Mail Cleaner restarts in about a minute.", 100)
            log.info("Update %s downloaded and verified; starting the updater task", info["latest"])
            self._start_task()
        except UpdateError as e:
            self._set("error", str(e))
            raise
        except Exception as e:
            log.exception("Update failed")
            self._set("error", f"The update didn't finish: {e}")
            raise UpdateError(self.state["message"]) from e
        finally:
            self._lock.release()

    def _sha_from_sums(self, info: dict) -> str | None:
        if not info.get("sums_url"):
            return None
        try:
            r = self._get(info["sums_url"], timeout=15, headers={"User-Agent": "MailCleaner"})
            r.raise_for_status()
            for line in r.text.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[-1].lstrip("*") == info.get("file"):
                    return parts[0]
        except Exception as e:
            log.warning("Couldn't read SHA256SUMS.txt: %s", e)
        return None

    def _download(self, url: str, target: Path, size: int) -> None:
        if not url or not url.startswith(f"https://github.com/{self.repo}/releases/download/"):
            raise UpdateError("The update link doesn't point to this app's GitHub releases.")
        if size > MAX_SIZE:
            raise UpdateError("The update file is unexpectedly large.")
        part = target.with_suffix(".part")
        done = 0
        with self._get(url, stream=True, timeout=60, headers={"User-Agent": "MailCleaner"}) as r:
            r.raise_for_status()
            with open(part, "wb") as f:
                for chunk in r.iter_content(chunk_size=256 * 1024):
                    if not chunk:
                        continue
                    f.write(chunk)
                    done += len(chunk)
                    if done > MAX_SIZE:
                        raise UpdateError("The update file is unexpectedly large.")
                    pct = int(done * 100 / size) if size else 0
                    self._set("downloading", f"Downloading the update ({done // (1024 * 1024)} MB)", min(pct, 99))
        part.replace(target)

    def _start_task(self) -> None:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        r = self._run(["schtasks", "/Run", "/TN", TASK_NAME], capture_output=True, text=True, timeout=30,
                      creationflags=flags)
        if r.returncode != 0:
            raise UpdateError("The updater isn't set up on this computer yet (it comes with version 1.1.0 and "
                              "later). Run the new installer once from GitHub; after that, updates work from here.")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def wait_quiet(service, timeout: float = 600) -> None:
    """Wait for a running mail check to finish before an automatic update replaces the app."""
    end = time.time() + timeout
    while getattr(service, "busy", False) and time.time() < end:
        time.sleep(5)
