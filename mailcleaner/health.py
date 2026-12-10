"""Plain-English health checks for the Home page and the toolbar alert.

Each problem is a dict:
    {"id", "level": "problem" | "tip", "title", "detail", "fix": {"label", "view", "mailbox"?} | None}
"problem" turns the toolbar pill amber ("Needs attention"); "tip" only shows on Home.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta

AI_CACHE_SECONDS = 60

# Words in a connector error that mean the stored sign-in no longer works.
SIGNIN_WORDS = re.compile(r"auth|sign.?in|password|credential|token|login|invalid_grant|401|403", re.I)


class AIProbe:
    """Asks Ollama whether it's up and has the model, at most once a minute (status is polled every few seconds)."""

    def __init__(self, classifier, clock=time.monotonic):
        self.classifier = classifier
        self._clock = clock
        self._at = None
        self._result = None

    def check(self, force: bool = False) -> dict:
        now = self._clock()
        if not force and self._result is not None and now - self._at < AI_CACHE_SECONDS:
            return self._result
        c = self.classifier
        model = getattr(c, "model", None)
        if not hasattr(c, "reachable"):  # test doubles and custom classifiers: assume fine
            result = {"checked": False, "reachable": True, "model": model, "model_ok": True, "models": []}
        else:
            up = bool(c.reachable())
            models = c.list_models() if up else []
            # Ollama lists "qwen2.5:7b"; a bare "qwen2.5" in settings means ":latest".
            want = model if not model or ":" in model else f"{model}:latest"
            ok = up and (not model or model in models or want in models)
            result = {"checked": True, "reachable": up, "model": model, "model_ok": ok, "models": models}
        self._at, self._result = now, result
        return result


def _short(err: str, limit: int = 160) -> str:
    err = " ".join(str(err).split())
    return err if len(err) <= limit else err[: limit - 1] + "…"


def problems(ai: dict, mailboxes: list[dict], paused: bool, preview_by_mailbox: dict[str, int]) -> list[dict]:
    """mailboxes: dicts with name, kind, enabled, dry_run, error (last run's error or None)."""
    out: list[dict] = []
    if not mailboxes:
        out.append({"id": "no_mailboxes", "level": "problem", "title": "No mailboxes connected yet",
                    "detail": "Add your Gmail or Hotmail so Mail Cleaner has something to check.",
                    "fix": {"label": "Add a mailbox", "view": "mailboxes"}})
    if not ai["reachable"]:
        out.append({"id": "ai_down", "level": "problem", "title": "Can't reach the AI",
                    "detail": "Ollama isn't answering, so new emails can't be sorted. Nothing is moved while it's down. "
                              "Make sure Ollama is running on the server (it shows a llama icon in the tray).",
                    "fix": {"label": "Check again", "view": "home", "recheck": True}})
    elif not ai["model_ok"]:
        out.append({"id": "model_missing", "level": "problem", "title": f"The model {ai['model']} isn't downloaded",
                    "detail": "Pick a model you have in Settings, or download this one with "
                              f"\"ollama pull {ai['model']}\" on the server.",
                    "fix": {"label": "Open Settings", "view": "settings"}})
    for m in mailboxes:
        if not m.get("enabled"):
            continue
        if m.get("error"):
            signin = bool(SIGNIN_WORDS.search(m["error"]))
            out.append({"id": f"mailbox_error:{m['name']}", "level": "problem",
                        "title": f"{m['name']} needs to sign in again" if signin else f"Couldn't check {m['name']}",
                        "detail": _short(m["error"]),
                        "fix": {"label": "Sign in again" if signin else "Open mailbox", "view": "mailboxes",
                                "mailbox": m["name"]}})
        elif m.get("dry_run") and preview_by_mailbox.get(m["name"]):
            n = preview_by_mailbox[m["name"]]
            out.append({"id": f"dry_run:{m['name']}", "level": "tip",
                        "title": f"{m['name']} is still in dry run",
                        "detail": f"{n} email{'s' if n != 1 else ''} would have been moved. Look through them in "
                                  "Quarantine log, and switch the mailbox to live when you're happy.",
                        "fix": {"label": "Review", "view": "quarantine"}})
    if paused:
        out.append({"id": "paused", "level": "tip", "title": "Checking is paused",
                    "detail": "New mail isn't being checked until you resume.",
                    "fix": {"label": "Resume", "view": "home", "control": "resume"}})
    return out


def daily_series(rows: list[dict], days: int, today: datetime | None = None) -> list[dict]:
    """Fill gaps so the chart always has `days` bars, oldest first. rows: {"day": "YYYY-MM-DD", ads, filed, checked}."""
    today = (today or datetime.now()).date()
    by_day = {r["day"]: r for r in rows}
    out = []
    for i in range(days - 1, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        r = by_day.get(d, {})
        out.append({"day": d, "ads": int(r.get("ads") or 0), "filed": int(r.get("filed") or 0),
                    "checked": int(r.get("checked") or 0)})
    return out
