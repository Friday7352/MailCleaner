"""Filter rules: "When an email is [type], and [timing], then [actions]".

A rule is a dict (as stored by Database.rules()):
  {"id", "name", "enabled", "builtin", "match": {...}, "timing": "now"|"read"|"days", "days": N,
   "actions": [{"type": "move", "folder": "Bills"}, {"type": "quarantine"}, {"type": "mark_read"},
               {"type": "star"}, {"type": "notify"}]}
match keys (all optional, combined with AND, at least one required):
  "category": one of models.CATEGORIES      "tag": a custom type name
  "sender": address or domain               "mailbox": mailbox name
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import Message, Verdict, bare_address

TIMINGS = ("now", "read", "days")
ACTION_TYPES = ("move", "quarantine", "mark_read", "star", "notify")
MOVE_TYPES = ("move", "quarantine")
MIN_CONFIDENCE = 0.7  # non-ad categories need at least this much certainty to trigger a filter


@dataclass
class Plan:
    move: tuple[dict, dict] | None = None          # (rule, action) — first rule that moves wins
    extras: list[tuple[dict, dict]] = field(default_factory=list)
    pending: list[dict] = field(default_factory=list)  # rules waiting on "read" / "days"


def sender_matches(pattern: str, sender: str) -> bool:
    pattern = pattern.strip().lower().lstrip("@")
    addr = bare_address(sender)
    if not pattern or not addr:
        return False
    if "@" in pattern:
        return addr == pattern
    domain = addr.rsplit("@", 1)[-1]
    return domain == pattern or domain.endswith("." + pattern)


def matches(rule: dict, msg: Message, verdict: Verdict | None, mailbox: str, threshold: float) -> bool:
    if verdict is None:
        return False
    m = rule.get("match") or {}
    category, tag, sender, box = m.get("category"), m.get("tag"), m.get("sender"), m.get("mailbox")
    if not (category or tag or sender):
        return False  # an empty rule never matches everything
    if box and box != mailbox:
        return False
    if category:
        if verdict.category != category:
            return False
        needed = threshold if category == "ad" else MIN_CONFIDENCE
        if verdict.confidence < needed:
            return False
    if tag and tag not in (verdict.tags or []):
        return False
    if sender and not sender_matches(sender, msg.sender):
        return False
    return True


def split_actions(rule: dict, plan: Plan, exempt: bool) -> None:
    for action in rule.get("actions") or []:
        kind = action.get("type")
        if kind not in ACTION_TYPES:
            continue
        if kind in MOVE_TYPES:
            if kind == "quarantine" and exempt:
                continue  # allowlisted senders and people you've emailed are never quarantined
            if plan.move is None:
                plan.move = (rule, action)
        else:
            plan.extras.append((rule, action))


def plan(rules: list[dict], msg: Message, verdict: Verdict | None, mailbox: str, threshold: float,
         exempt: bool) -> Plan:
    p = Plan()
    for rule in rules:
        if not rule.get("enabled", True) or not matches(rule, msg, verdict, mailbox, threshold):
            continue
        if rule.get("timing", "now") != "now":
            p.pending.append(rule)
            continue
        split_actions(rule, p, exempt)
    return p


KIND_WORDS = {"ad": "an ad", "code": "a one-time code", "receipt": "a receipt", "shipping": "a shipping update",
              "bill": "a bill", "security": "a security alert", "personal": "a personal email",
              "other": "something else useful"}
ACTION_WORDS = {"quarantine": "send to Quarantine", "mark_read": "mark as read", "star": "star it",
                "notify": "notify Discord"}


def describe(rule: dict) -> str:
    """Plain-English summary for logs and the UI, e.g. "When an email is a bill, after it's read: move to Bills"."""
    m = rule.get("match") or {}
    parts = []
    if m.get("category"):
        parts.append(f"is {KIND_WORDS.get(m['category'], m['category'])}")  # 2.3: "is a bill", not "is bill"
    if m.get("tag"):
        parts.append(f"is your \u201c{m['tag']}\u201d type")
    if m.get("sender"):
        parts.append(f"is from {m['sender']}")
    if m.get("mailbox"):
        parts.append(f"is in {m['mailbox']}")
    days = int(rule.get("days") or 0)
    when = {"now": "right away", "read": "after it's read", "days": f"after {days} day{'s' if days != 1 else ''}"}
    acts = ", ".join(f"move to {a['folder']}" if a.get("type") == "move" and a.get("folder")
                     else ACTION_WORDS.get(a.get("type", ""), a.get("type", "")) for a in rule.get("actions", []))
    return f"When an email {' and '.join(parts) or '(matches anything)'}, {when.get(rule.get('timing', 'now'))}: {acts}"
