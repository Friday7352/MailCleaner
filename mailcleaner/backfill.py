"""Apply one filter to mail already in the inbox: preview first, then apply on request."""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta, timezone

from . import rules as rules_mod
from .classifier import html_to_text
from .engine import _exempt
from .models import Message, Verdict

log = logging.getLogger(__name__)

MAX_PER_MAILBOX = 1000
MAX_CLASSIFY = 300
PAGE = 50
ACTION_WORDS = {"mark_read": "mark read", "star": "star", "notify": "notify"}


def _fingerprint(rule: dict) -> str:
    return json.dumps({k: rule.get(k) for k in ("match", "actions", "timing", "days", "enabled")}, sort_keys=True)


def _parse_date(value) -> datetime | None:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class BackfillJob:
    def __init__(self, job_id: str, rule: dict):
        self.id = job_id
        self.rule = rule
        self.fingerprint = _fingerprint(rule)
        self.state = "scanning"
        self.progress = "Starting…"
        self.items: list[dict] = []
        self.notes: list[str] = []
        self.result: dict = {}
        self.error: str | None = None
        self.cancelled = False
        self.thread: threading.Thread | None = None
        self.started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def to_dict(self) -> dict:
        now = sum(1 for i in self.items if i["when"] == "now")
        return {"id": self.id, "rule_id": self.rule.get("id"), "rule_name": self.rule.get("name"), "state": self.state,
                "progress": self.progress, "items": self.items, "notes": self.notes, "result": self.result,
                "error": self.error, "count_now": now, "count_wait": len(self.items) - now,
                "started_at": self.started_at}


def summarize(move, extras, when: str, rule: dict) -> str:
    parts = []
    if move:
        parts.append("Quarantine" if move["type"] == "quarantine" else f"Move to {move.get('folder')}")
    parts += [ACTION_WORDS.get(a, a) for a in extras]
    text = ", ".join(parts) or "nothing"
    text = text[0].upper() + text[1:]
    if when == "wait":
        text += " after you read it" if rule.get("timing") == "read" else f" after {rule.get('days')} days"
    return text


def _verdict_for(service, mb_name, meta, needs_ai, custom, budget, viewer) -> tuple[Verdict | None, str]:
    """Returns (verdict, source) where source is none|stored|ai|skipped|capped."""
    if not needs_ai:
        return Verdict("other", 1.0, ""), "none"
    row = service.db.decision_for(mb_name, meta["id"])
    if row and row.get("category"):
        tags = [t for t in (row.get("tags") or "").split(",") if t]
        return Verdict(row["category"], row.get("confidence") or 0.0, row.get("reason") or "", tags), "stored"
    if budget["left"] <= 0:
        return None, "capped"
    budget["left"] -= 1
    try:
        full = viewer.get_message(meta["id"])
    except Exception as e:
        log.info("backfill: couldn't open %s: %s", meta["id"], e)
        return None, "skipped"
    body = full.get("text") or html_to_text(full.get("html") or "")
    msg = Message(id=meta["id"], mailbox=mb_name, sender=meta.get("sender", ""), sender_name=meta.get("sender_name", ""),
                  subject=meta.get("subject", ""), received_at=_parse_date(meta.get("date")) or datetime.now(timezone.utc),
                  body_text=body)
    clf = service.classifier
    v = clf.classify(msg, custom) if custom else clf.classify(msg)
    return v, ("ai" if v else "skipped")


def run_preview(service, job: BackfillJob) -> None:
    rule = job.rule
    match = rule.get("match") or {}
    needs_ai = bool(match.get("category") or match.get("tag"))
    custom = service.db.custom_types() if needs_ai else {}
    threshold = float(service.db.get_setting("threshold", str(service.cfg.threshold)))
    budget = {"left": MAX_CLASSIFY}
    counts = {"stored": 0, "ai": 0, "skipped": 0, "capped": 0}
    try:
        service.reload()
        for mb in service.cfg.mailboxes:
            if not mb.enabled or (match.get("mailbox") and match["mailbox"] != mb.name):
                continue
            job.progress = f"Reading {mb.name}'s inbox…"
            viewer = service.viewer(mb.name)
            inbox = next((f["id"] for f in viewer.list_folders() if f["role"] == "inbox"), None)
            if inbox is None:
                job.notes.append(f"{mb.name}: couldn't find the inbox.")
                continue
            metas, offset = [], 0
            while len(metas) < MAX_PER_MAILBOX and not job.cancelled:
                page = viewer.list_messages(inbox, offset, PAGE)
                metas += page["messages"]
                offset += PAGE
                if not page.get("has_more"):
                    break
            if len(metas) >= MAX_PER_MAILBOX:
                job.notes.append(f"{mb.name}: looked at the newest {MAX_PER_MAILBOX} emails in the inbox.")
            for n, meta in enumerate(metas[:MAX_PER_MAILBOX], 1):
                if job.cancelled:
                    break
                used = MAX_CLASSIFY - budget["left"]
                job.progress = (f"Checking {mb.name}: {n} of {min(len(metas), MAX_PER_MAILBOX)}"
                                + (f" (the AI has checked {used} older email{'s' if used != 1 else ''} so far)"
                                   if used else ""))
                verdict, source = _verdict_for(service, mb.name, meta, needs_ai, custom, budget, viewer)
                counts[source] = counts.get(source, 0) + 1
                if verdict is None:
                    continue
                msg = Message(id=meta["id"], mailbox=mb.name, sender=meta.get("sender", ""),
                              sender_name=meta.get("sender_name", ""), subject=meta.get("subject", ""),
                              received_at=_parse_date(meta.get("date")) or datetime.now(timezone.utc), body_text="")
                if not rules_mod.matches(rule, msg, verdict, mb.name, threshold):
                    continue
                plan = rules_mod.Plan()
                rules_mod.split_actions(rule, plan, exempt=_exempt(service.db, mb.name, msg.sender) is not None)
                move = dict(plan.move[1]) if plan.move else None
                extras = [a.get("type") for _, a in plan.extras if a.get("type") != "notify"]
                if not move and not extras:
                    continue
                when = "now"
                if rule.get("timing") == "read" and meta.get("unread"):
                    when = "wait"
                elif rule.get("timing") == "days":
                    received = _parse_date(meta.get("date"))
                    if received and received > datetime.now(timezone.utc) - timedelta(days=int(rule.get("days") or 0)):
                        when = "wait"
                job.items.append({"mailbox": mb.name, "id": meta["id"], "sender": meta.get("sender", ""),
                                  "sender_name": meta.get("sender_name", ""), "subject": meta.get("subject", ""),
                                  "date": meta.get("date"), "when": when, "move": move, "extras": extras,
                                  "unread": bool(meta.get("unread")),
                                  "verdict": ({"category": verdict.category, "confidence": verdict.confidence,
                                               "reason": verdict.reason, "tags": verdict.tags} if needs_ai else None),
                                  "summary": summarize(move, extras, when, rule)})
        for name in sorted({i["mailbox"] for i in job.items}):
            if service.cfg.mailbox(name).dry_run:
                job.notes.append(f"{name} is in dry run, but Apply will still move these emails.")
        if counts["ai"]:
            job.notes.append(f"The AI checked {counts['ai']} older email{'s' if counts['ai'] != 1 else ''} "
                             "it hadn't seen before.")
        if counts["skipped"]:
            job.notes.append(f"{counts['skipped']} email{'s' if counts['skipped'] != 1 else ''} couldn't be checked "
                             "(is Ollama running?) and were left out.")
        if counts["capped"]:
            job.notes.append(f"{counts['capped']} more weren't checked because a preview checks at most "
                             f"{MAX_CLASSIFY} new emails with the AI. Run the preview again after applying to continue.")
        job.state = "cancelled" if job.cancelled else "ready"
        job.progress = ("Cancelled." if job.cancelled else
                        f"Found {len(job.items)} matching email{'s' if len(job.items) != 1 else ''}.")
    except Exception as e:
        log.exception("backfill preview failed")
        job.state, job.error = "error", f"The preview stopped: {e}"


def run_apply(service, job: BackfillJob) -> None:
    current = service.db.rule(job.rule["id"]) if job.rule.get("id") else None
    if not current or _fingerprint(current) != job.fingerprint:
        job.state, job.error = "error", "This filter changed since the preview. Preview again."
        return
    job.state = "applying"
    res = {"quarantined": 0, "filed": 0, "marked": 0, "waiting": 0, "failed": 0, "errors": []}
    rule = job.rule
    db = service.db
    for n, item in enumerate(job.items, 1):
        if job.cancelled:
            break
        job.progress = f"Applying {n} of {len(job.items)}…"
        mb, mid = item["mailbox"], item["id"]
        verdict = None
        if item.get("verdict"):
            vd = item["verdict"]
            verdict = Verdict(vd["category"], vd["confidence"], vd.get("reason") or "", vd.get("tags") or [])
        msg = Message(id=mid, mailbox=mb, sender=item["sender"], sender_name=item.get("sender_name", ""),
                      subject=item["subject"], received_at=_parse_date(item.get("date")) or datetime.now(timezone.utc),
                      body_text="")
        try:
            viewer = service.viewer(mb)
            row = db.decision_for(mb, mid)
            if item["when"] == "wait":
                due = None
                if rule.get("timing") == "days":
                    received = _parse_date(item.get("date")) or datetime.now(timezone.utc)
                    due = (received + timedelta(days=int(rule.get("days") or 0))).isoformat()
                if not row:
                    db.record_decision(mb, msg, verdict, "kept", rule=rule.get("name"))
                db.add_pending(mb, mid, rule["id"], rule["timing"], due, item["sender"], item["subject"])
                res["waiting"] += 1
                continue
            move = item.get("move")
            if move:
                if move["type"] == "quarantine":
                    viewer.quarantine(mid)
                    status, folder = "quarantined", None
                else:
                    viewer.move_to_folder(mid, move["folder"])
                    status, folder = "filed", move["folder"]
                if row:
                    db.set_status(mb, mid, status, filed=folder)
                else:
                    db.record_decision(mb, msg, verdict, status, filed=folder, rule=rule.get("name"))
                db.log_filter(mb, mid, item["sender"], item["subject"], rule.get("name", ""),
                              "quarantine" if status == "quarantined" else "move", folder or "")
                res[status] += 1
            for extra in item.get("extras") or []:
                if extra == "mark_read":
                    viewer.mark_read(mid)
                elif extra == "star":
                    viewer.star(mid)
                db.log_filter(mb, mid, item["sender"], item["subject"], rule.get("name", ""), extra, "")
            if not move and item.get("extras"):
                res["marked"] += 1
        except Exception as e:
            res["failed"] += 1
            if len(res["errors"]) < 5:
                res["errors"].append(f"{item['subject'][:60]}: {e}")
    for name in {i["mailbox"] for i in job.items}:
        try:
            v = service.viewer(name)
            if hasattr(v, "_folder_cache"):
                v._folder_cache = None
        except Exception:
            pass
    job.result = res
    job.state = "cancelled" if job.cancelled else "done"
    done = res["quarantined"] + res["filed"] + res["marked"]
    job.progress = (f"Done: {done} email{'s' if done != 1 else ''} handled"
                    + (f", {res['waiting']} waiting until read" if res["waiting"] and rule.get("timing") == "read" else
                       f", {res['waiting']} waiting" if res["waiting"] else "")
                    + (f", {res['failed']} couldn't be moved" if res["failed"] else "") + ".")


def _guarded(target, service, job) -> None:
    """Never leave a job looking 'running' if something unexpected escapes."""
    try:
        target(service, job)
    except Exception as e:
        log.exception("backfill job crashed")
        job.state, job.error = "error", f"The preview stopped: {e}"
    finally:
        if job.state in ("scanning", "applying"):
            job.state, job.error = "error", job.error or "This preview stopped unexpectedly. Start it again."


def start(target, service, job) -> threading.Thread:
    t = threading.Thread(target=_guarded, args=(target, service, job), daemon=True, name="backfill")
    job.thread = t
    t.start()
    return t
