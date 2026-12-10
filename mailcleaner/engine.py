"""Core loop for one mailbox: classify new mail, apply filter rules, handle delayed rules."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from . import explain, rules as rules_mod
from .config import Config, MailboxConfig
from .db import Database
from .maintenance import detect_rescues, purge
from .models import Message, Verdict, bare_address

log = logging.getLogger(__name__)

MAX_CONSECUTIVE_ERRORS = 5  # model unreachable: stop and retry next run
CONTACT_REFRESH_HOURS = 24
OVERLAP = timedelta(days=1)  # re-scan window behind last success (dedupe makes this free)
MOVED_STATUSES = ("quarantined", "filed", "trashed", "moved")


def effective_settings(cfg: Config, db: Database, mb: MailboxConfig) -> dict:
    """Live settings for a run. v2: dry run lives on the mailbox row; the rest in the settings table."""
    return {
        "threshold": float(db.get_setting("threshold", str(cfg.threshold))),
        "model": db.get_setting("model", cfg.model),
        "poll_minutes": int(db.get_setting("poll_minutes", str(cfg.poll_minutes))),
        "retention_days": int(db.get_setting("retention_days", str(cfg.retention_days))),
        "dry_run": mb.dry_run,
    }


def decide(verdict: Verdict | None, threshold: float, dry_run: bool) -> str:
    """v1 ad-only decision, kept for callers that don't use rules."""
    if verdict is None:
        return "error"
    if verdict.category == "ad" and verdict.confidence >= threshold:
        return "would_quarantine" if dry_run else "quarantined"
    return "kept"


def _refresh_contacts(provider, db: Database, mailbox: str) -> None:
    last = db.get_state(mailbox, "contacts_at")
    if last and datetime.fromisoformat(last) > datetime.now(timezone.utc) - timedelta(hours=CONTACT_REFRESH_HOURS):
        return
    try:
        db.add_contacts(mailbox, provider.sent_recipients())
        db.set_state(mailbox, "contacts_at", datetime.now(timezone.utc).isoformat())
    except Exception as e:  # non-fatal: classification still runs
        log.warning("[%s] contact refresh failed: %s", mailbox, e)


def _exempt(db: Database, mailbox: str, sender: str) -> str | None:
    addr = bare_address(sender)
    if db.is_allowed(addr):
        return "allowlisted"
    if db.is_contact(mailbox, addr):
        return "contact"
    return None


def apply_extras(provider, db: Database, mb: MailboxConfig, msg_id: str, sender: str, subject: str,
                 extras, dry: bool, notifier=None) -> None:
    """Mark read / star / notify. Failures are logged, never fatal."""
    for rule, action in extras:
        kind = action.get("type")
        try:
            if dry:
                pass
            elif kind == "mark_read":
                provider.mark_read(msg_id)
            elif kind == "star":
                provider.star(msg_id)
            elif kind == "notify" and notifier is not None:
                notifier.queue(mb.name, sender, subject, rule.get("name", ""))
            db.log_filter(mb.name, msg_id, sender, subject, rule.get("name", ""), kind, "", dry=dry)
        except Exception as e:
            log.warning("[%s] %s failed for %s: %s", mb.name, kind, msg_id, e)


def apply_move(provider, db: Database, mb: MailboxConfig, msg_id: str, sender: str, subject: str,
               move, dry: bool) -> tuple[str, str | None]:
    """Returns (action label, folder). Raises if the mail server refuses."""
    rule, action = move
    if action["type"] == "quarantine":
        if not dry:
            provider.quarantine(msg_id)
        if not rule.get("builtin"):
            db.log_filter(mb.name, msg_id, sender, subject, rule.get("name", ""), "quarantine", "", dry=dry)
        return ("would_quarantine" if dry else "quarantined"), None
    folder = (action.get("folder") or "").strip() or "Filed"
    if not dry:
        provider.move_to_folder(msg_id, folder)
    db.log_filter(mb.name, msg_id, sender, subject, rule.get("name", ""), "move", folder, dry=dry)
    return ("would_file" if dry else "filed"), folder


def process_pending(provider, db: Database, mb: MailboxConfig, dry: bool, notifier=None, on_event=None) -> dict:
    """Run rules that were waiting for "after I've read it" / "after N days"."""
    done = {"filed": 0, "quarantined": 0}
    now = datetime.now(timezone.utc)
    for item in db.pending(mb.name):
        rule = db.rule(item["rule_id"])
        mid = item["message_id"]
        dec = db.decision_for(mb.name, mid)
        if not rule or not rule["enabled"] or (dec and dec.get("status") in MOVED_STATUSES):
            db.drop_pending(item["id"]); continue
        try:
            if provider.location(mid) != "inbox":
                db.drop_pending(item["id"]); continue  # the user moved or deleted it already
            if item["timing"] == "read" and not provider.is_read(mid):
                continue
            if item["timing"] == "days" and item["due_at"] and datetime.fromisoformat(item["due_at"]) > now:
                continue
        except Exception as e:
            log.warning("[%s] pending check failed for %s: %s", mb.name, mid, e)
            continue
        p = rules_mod.Plan()
        rules_mod.split_actions(rule, p, exempt=_exempt(db, mb.name, item["sender"] or "") is not None)
        sender, subject = item["sender"] or "", item["subject"] or ""
        try:
            label = None
            if p.move:
                label, folder = apply_move(provider, db, mb, mid, sender, subject, p.move, dry)
                if not dry:
                    db.set_status(mb.name, mid, "filed" if folder else "quarantined", filed=folder)
                    done["filed" if folder else "quarantined"] += 1
            apply_extras(provider, db, mb, mid, sender, subject, p.extras, dry, notifier)
            if on_event:
                why = "You read it" if item["timing"] == "read" else f"It's been in your inbox {rule.get('days')} days"
                dest = (f"to {folder}" if p.move and folder else "to Quarantine" if p.move else "")
                verb = "would move it" if dry else "moved it"
                acts = ", ".join(a.get("type", "").replace("_", " ") for _, a in p.extras)
                did = f"{verb} {dest}".strip() if p.move else f"did: {acts}" if acts else "had nothing to do"
                on_event({"kind": "pending_done", "mailbox": mb.name, "sender": sender, "subject": subject,
                          "outcome": label or "kept", "rule": rule.get("name"), "folder": folder if p.move else None,
                          "dry": dry, "sentence": f"{why}, so your “{rule.get('name')}” filter {did}."})
        except Exception as e:
            log.warning("[%s] delayed filter failed for %s: %s", mb.name, mid, e)
            continue
        db.drop_pending(item["id"])
    return done


def run_mailbox(provider, db: Database, classifier, mb: MailboxConfig, cfg: Config, notifier=None,
                on_event=None) -> dict:
    s = effective_settings(cfg, db, mb)
    if hasattr(classifier, "model"):
        classifier.model = s["model"]
    if hasattr(classifier, "use_gpu"):
        classifier.use_gpu = cfg.use_gpu
    dry = s["dry_run"]
    counts = dict(seen=0, quarantined=0, would_quarantine=0, kept=0, skipped=0, errors=0, rescued=0, purged=0,
                  filed=0, would_file=0, waiting=0)
    emit = on_event or (lambda e: None)
    emit({"kind": "mailbox_start", "mailbox": mb.name, "dry": dry,
          "sentence": f"Checking {mb.name}{' (dry run: nothing will be moved)' if dry else ''}…"})
    run_id = db.start_run(mb.name)
    started = datetime.now(timezone.utc)
    error = None
    try:
        if not dry:
            counts["rescued"] = detect_rescues(provider, db, mb.name, on_event=emit)
            counts["purged"] = purge(provider, db, mb.name, s["retention_days"], on_event=emit)
        _refresh_contacts(provider, db, mb.name)
        done = process_pending(provider, db, mb, dry, notifier, on_event=emit)
        counts["filed"] += done["filed"]
        counts["quarantined"] += done["quarantined"]

        active_rules = db.rules(enabled_only=True)
        custom = db.custom_types()
        last_ok = db.get_state(mb.name, "last_success")
        since = (datetime.fromisoformat(last_ok) - OVERLAP if last_ok
                 else started - timedelta(days=cfg.backfill_days))

        consecutive_errors = 0
        for msg in provider.list_inbox(since, skip=lambda mid: db.seen(mb.name, mid)):
            if db.seen(mb.name, msg.id):
                continue
            counts["seen"] += 1
            action = handle_message(provider, db, classifier, mb, msg, active_rules, custom, s["threshold"],
                                    dry, notifier, on_event=emit)
            if action in ("allowlisted", "contact"):
                counts["skipped"] += 1
            elif action == "waiting":
                counts["waiting"] += 1
            else:
                counts["errors" if action == "error" else action] += 1
            consecutive_errors = consecutive_errors + 1 if action == "error" else 0
            if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                error = f"Stopped after {MAX_CONSECUTIVE_ERRORS} errors in a row (is Ollama running?)"
                break

        if error is None:
            db.set_state(mb.name, "last_success", started.isoformat())
    except Exception as e:
        log.exception("[%s] run failed", mb.name)
        error = f"{type(e).__name__}: {e}"
    finally:
        db.finish_run(run_id, counts, error)
        emit({"kind": "mailbox_done", "mailbox": mb.name, "counts": dict(counts), "error": error,
              "sentence": explain.mailbox_summary(mb.name, counts, error)})
    log.info("[%s] run done: %s%s", mb.name, counts, f" ERROR {error}" if error else "")
    return counts


def handle_message(provider, db: Database, classifier, mb: MailboxConfig, msg: Message, active_rules, custom,
                   threshold: float, dry: bool, notifier=None, on_event=None) -> str:
    """Classify one email and apply filters. Returns the counter to bump:
    quarantined / would_quarantine / filed / would_file / waiting / kept / allowlisted / contact / error."""
    exempt = _exempt(db, mb.name, msg.sender)
    event = {"kind": "email", "mailbox": mb.name, "message_id": msg.id, "sender": bare_address(msg.sender),
             "sender_name": msg.sender_name, "subject": msg.subject, "dry": dry}
    emit = on_event or (lambda e: None)
    verdict = classifier.classify(msg, custom) if custom else classifier.classify(msg)
    if verdict is None:
        db.record_decision(mb.name, msg, None, "error")
        emit({**event, "outcome": "error", "sentence": explain.sentence("error")})
        return "error"
    event.update(category=verdict.category, confidence=verdict.confidence, tags=verdict.tags, reason=verdict.reason)
    p = rules_mod.plan(active_rules, msg, verdict, mb.name, threshold, exempt is not None)
    action, folder, rule_name = (exempt or "kept"), None, None
    if p.move:
        rule_name = p.move[0].get("name")
        try:
            action, folder = apply_move(provider, db, mb, msg.id, msg.sender, msg.subject, p.move, dry)
        except Exception as e:
            log.warning("[%s] move failed for %s: %s", mb.name, msg.id, e)
            db.record_decision(mb.name, msg, verdict, "error", rule=rule_name)
            emit({**event, "outcome": "error", "rule": rule_name,
                  "sentence": f"{explain.looks_like(verdict.category, verdict.confidence)} Moving it failed "
                              f"({e}). It will try again on the next check."})
            return "error"
    waiting = [] if p.move else p.pending
    if waiting and not rule_name:
        rule_name = waiting[0].get("name")
    db.record_decision(mb.name, msg, verdict, action, filed=folder, rule=rule_name)
    apply_extras(provider, db, mb, msg.id, msg.sender, msg.subject, p.extras, dry, notifier)
    for rule in waiting:  # delayed rules only matter while the email is still in the inbox
        due = None
        if rule.get("timing") == "days":
            due = (datetime.now(timezone.utc) + timedelta(days=int(rule.get("days") or 0))).isoformat()
        db.add_pending(mb.name, msg.id, rule["id"], rule["timing"], due, bare_address(msg.sender), msg.subject)

    if p.move:
        outcome = action
    elif waiting:
        outcome = "waiting_read" if waiting[0].get("timing") == "read" else "waiting_days"
    else:
        outcome = {"allowlisted": "kept_allowlist", "contact": "kept_contact"}.get(action, "kept")
    extras = [a.get("type") for _, a in p.extras]
    sentence = explain.sentence(outcome, verdict.category, verdict.confidence, rule_name, folder, dry,
                                verdict.tags, days=waiting[0].get("days") if waiting else None)
    if extras:
        names = {"mark_read": "marked it read", "star": "starred it", "notify": "sent a Discord alert"}
        sentence += " Also " + (" and ".join(names.get(x, x) for x in extras) if not dry
                                else "would have " + " and ".join(names.get(x, x) for x in extras)) + "."
    emit({**event, "outcome": outcome, "rule": rule_name, "folder": folder, "extras": extras,
          "pending": [r.get("name") for r in waiting], "sentence": sentence})
    if outcome.startswith("waiting") and action == "kept":
        return "waiting"
    return action
