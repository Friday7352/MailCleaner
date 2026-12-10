"""Plain-English explanations of what Mail Cleaner decided and why (one sentence per email)."""
from __future__ import annotations

THING = {
    "ad": "an ad", "code": "a one-time code", "receipt": "a receipt", "shipping": "a shipping update",
    "bill": "a bill", "security": "a security alert", "personal": "a personal email", "other": "a useful email",
}


def sure(confidence: float | None) -> str:
    if confidence is None:
        return "unsure"
    if confidence >= 0.90:
        return "very sure"
    if confidence >= 0.75:
        return "fairly sure"
    return "unsure"


def q(name: str | None) -> str:
    return f"“{name}”" if name else "a"


def looks_like(category: str | None, confidence: float | None, tags=None) -> str:
    if not category:
        return ""
    pct = f"{round((confidence or 0) * 100)}%"
    text = f"Looks like {THING.get(category, 'an email')} ({sure(confidence)}, {pct})."
    if tags:
        text += f" Matches your type{'s' if len(tags) > 1 else ''} " + ", ".join(f"“{t}”" for t in tags) + "."
    return text


def sentence(outcome: str, category: str | None = None, confidence: float | None = None, rule: str | None = None,
             folder: str | None = None, dry: bool = False, tags=None, days: int | None = None) -> str:
    if outcome == "error":
        return "The AI couldn't check this email yet. It will try again on the next check."
    head = looks_like(category, confidence, tags)
    tail = {
        "quarantined": f"Moved to Quarantine by your {q(rule)} filter.",
        "would_quarantine": f"Would move to Quarantine by your {q(rule)} filter. Dry run, so nothing was moved.",
        "filed": f"Moved to {folder} by your {q(rule)} filter.",
        "would_file": f"Would move to {folder} by your {q(rule)} filter. Dry run, so nothing was moved.",
        "waiting_read": f"Waiting in your inbox: your {q(rule)} filter files it after you read it.",
        "waiting_days": f"Waiting in your inbox: your {q(rule)} filter acts on it after {days or 'a few'} days.",
        "kept_allowlist": "The sender is on your allowlist, so it stays in your inbox.",
        "kept_contact": "You've emailed this sender before, so it stays in your inbox.",
        "kept": ("Not sure enough to move it, so it stays in your inbox." if category == "ad"
                 else "No filter applies, so it stays in your inbox."),
    }.get(outcome, "")
    return f"{head} {tail}".strip()


def mailbox_summary(mailbox: str, counts: dict, error: str | None = None) -> str:
    if error:
        return f"{mailbox}: the check stopped. {error}"
    seen = counts.get("seen", 0)
    parts = []
    ads = counts.get("quarantined", 0) + counts.get("would_quarantine", 0)
    filed = counts.get("filed", 0) + counts.get("would_file", 0)
    waiting = counts.get("waiting", 0)
    kept = counts.get("kept", 0) + counts.get("skipped", 0)
    if ads:
        parts.append(f"{ads} ad{'s' if ads != 1 else ''}{' (dry run)' if counts.get('would_quarantine') else ''}")
    if filed:
        parts.append(f"{filed} filed{' (dry run)' if counts.get('would_file') else ''}")
    if waiting:
        parts.append(f"{waiting} waiting until read")
    if kept:
        parts.append(f"{kept} kept")
    if counts.get("errors"):
        parts.append(f"{counts['errors']} to retry")
    if not seen:
        extra = ", ".join(parts) if parts else ""
        return f"{mailbox}: no new mail." + (f" Also: {extra}." if extra else "")
    return f"{mailbox}: {seen} new email{'s' if seen != 1 else ''} checked: " + ", ".join(parts) + "."
