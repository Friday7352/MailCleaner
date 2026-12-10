"""Weekly status report, emailed to the owner's own Gmail address via Gmail SMTP + app password."""
from __future__ import annotations

import html
import logging
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from . import runtime
from .db import Database
from .vault import SecretStore, app_password_key

log = logging.getLogger(__name__)

SMTP_HOST, SMTP_PORT = "smtp.gmail.com", 587
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def sender_mailbox(db: Database) -> dict | None:
    """The first enabled Gmail (app password) mailbox: the report is sent from and to it."""
    return next((m for m in db.mailboxes() if m["kind"] == "gmail_imap" and m["enabled"] and m["address"]), None)


def unavailable_reason(db: Database, vault: SecretStore) -> str | None:
    mb = sender_mailbox(db)
    if mb is None:
        return "The weekly report is sent through a Gmail mailbox with an app password. Add one on the Mailboxes page."
    if not vault.get(app_password_key(mb["name"])):
        return f"The app password for {mb['name']} is missing."
    return None


def last_slot(db: Database, now: datetime) -> datetime:
    """The most recent scheduled report time at or before `now` (local server time)."""
    day = int(runtime.get(db, "report_day"))
    hh, mm = (int(x) for x in runtime.get(db, "report_time").split(":"))
    local = now.astimezone()
    slot = local.replace(hour=hh, minute=mm, second=0, microsecond=0)
    slot -= timedelta(days=(slot.weekday() - day) % 7)
    if slot > local:
        slot -= timedelta(days=7)
    return slot


def due(db: Database, now: datetime | None = None) -> bool:
    """True when the latest slot has passed and no report was sent since (so a missed slot sends once)."""
    if not runtime.get_bool(db, "report_enabled"):
        return False
    now = now or datetime.now(timezone.utc)
    last = runtime.get(db, "last_report_at")
    slot = last_slot(db, now)
    if not last:
        # First week after install: don't send immediately for a slot that passed before we existed.
        installed = db.get_setting("report_armed_at")
        if not installed:
            db.set_setting("report_armed_at", now.isoformat())
            return False
        return datetime.fromisoformat(installed) < slot
    return datetime.fromisoformat(last) < slot


def build_report(db: Database, since: datetime, until: datetime, status: dict) -> tuple[str, str, str]:
    stats = db.stats_since(since.astimezone(timezone.utc).isoformat(timespec="seconds"))
    mailboxes = {m["name"]: m for m in db.mailboxes()}
    review = [a["pattern"] for a in db.allowlist() if not a["reviewed"]]
    errors = [(r["mailbox"], r["error"]) for r in db.runs(200)
              if r["error"] and (r["started_at"] or "") >= since.astimezone(timezone.utc).isoformat()]
    total_q = sum(v.get("quarantined", 0) for v in stats["per_mailbox"].values())
    subject = f"Mail Cleaner weekly report: {total_q} ads quarantined"
    period = f"{since.astimezone():%b %d} to {until.astimezone():%b %d, %Y}"

    rows_txt, rows_html = [], []
    for name in sorted(set(mailboxes) | set(stats["per_mailbox"])):
        c = stats["per_mailbox"].get(name, {})
        checked = sum(n for k, n in c.items() if k != "rescued")
        mode = "dry run" if mailboxes.get(name, {}).get("dry_run") else "live"
        cells = [name, mode, checked, c.get("quarantined", 0) + c.get("would_quarantine", 0),
                 c.get("filed", 0) + c.get("would_file", 0), c.get("rescued", 0)]
        rows_txt.append(f"  {name} ({mode}): {cells[2]} checked, {cells[3]} ads, {cells[4]} filed, {cells[5]} rescued")
        rows_html.append("<tr>" + "".join(f"<td style='padding:6px 10px;border-bottom:1px solid #eee'>"
                                          f"{html.escape(str(x))}</td>" for x in cells) + "</tr>")
    filed_txt = [f"  {f['rule_name']} ({f['mailbox']}): {f['n']}" for f in stats["filed"]] or ["  nothing filed"]
    top_txt = [f"  {t['sender']}: {t['n']}" for t in stats["top_senders"]] or ["  none"]
    attention = ([f"New senders kept automatically: {', '.join(review[:10])}"] if review else []) + \
                [f"{m}: {e}" for m, e in errors[:5]]
    state = "paused" if status.get("paused") else "running"

    text = "\n".join([
        f"Mail Cleaner weekly report ({period})", f"Status: {state}", "", "Mailboxes:", *rows_txt, "",
        "Filed by your filters:", *filed_txt, "", "Top quarantined senders:", *top_txt, "",
        "Needs a look:", *([f"  {a}" for a in attention] or ["  nothing"]),
    ])
    li = lambda items: "".join(f"<li>{html.escape(i.strip())}</li>" for i in items)  # noqa: E731
    body = f"""<!doctype html><html><body style="margin:0;background:#f5f5f7;font-family:-apple-system,
Segoe UI,Helvetica,Arial,sans-serif;color:#1d1d1f">
<div style="max-width:640px;margin:24px auto;background:#fff;border-radius:14px;padding:24px 28px">
<div style="font-size:13px;color:#86868b">{html.escape(period)} · {state}</div>
<h1 style="font-size:22px;font-weight:600;margin:4px 0 18px">{total_q} ads quarantined this week</h1>
<table style="border-collapse:collapse;width:100%;font-size:14px">
<tr style="color:#86868b;text-align:left"><th style="padding:6px 10px">Mailbox</th><th style="padding:6px 10px">Mode</th>
<th style="padding:6px 10px">Checked</th><th style="padding:6px 10px">Ads</th><th style="padding:6px 10px">Filed</th>
<th style="padding:6px 10px">Rescued</th></tr>{''.join(rows_html)}</table>
<h2 style="font-size:15px;margin:22px 0 6px">Filed by your filters</h2><ul style="margin:0;padding-left:18px">{li(filed_txt)}</ul>
<h2 style="font-size:15px;margin:22px 0 6px">Top quarantined senders</h2><ul style="margin:0;padding-left:18px">{li(top_txt)}</ul>
<h2 style="font-size:15px;margin:22px 0 6px">Needs a look</h2><ul style="margin:0;padding-left:18px">{li(attention or ['nothing'])}</ul>
<p style="font-size:12px;color:#86868b;margin-top:24px">Sent by Mail Cleaner on your server, to you only.</p>
</div></body></html>"""
    return subject, body, text


def send_report(db: Database, vault: SecretStore, status: dict, smtp_factory=smtplib.SMTP,
                now: datetime | None = None, mark_sent: bool = True) -> str | None:
    """Send the report. Returns None on success, else a short error message."""
    reason = unavailable_reason(db, vault)
    if reason:
        return reason
    mb = sender_mailbox(db)
    now = now or datetime.now(timezone.utc)
    subject, body_html, body_text = build_report(db, now - timedelta(days=7), now, status)
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, f"Mail Cleaner <{mb['address']}>", mb["address"]
    msg.set_content(body_text)
    msg.add_alternative(body_html, subtype="html")
    try:
        with smtp_factory(SMTP_HOST, SMTP_PORT, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(mb["address"], vault.get(app_password_key(mb["name"])))
            smtp.send_message(msg, from_addr=mb["address"], to_addrs=[mb["address"]])
    except Exception as e:
        log.warning("Weekly report failed: %s", e)
        return f"Couldn't send the report: {e}"
    if mark_sent:
        db.set_setting("last_report_at", now.isoformat())
    return None
