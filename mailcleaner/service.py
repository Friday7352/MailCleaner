"""The running app: checking loop, pause/resume, GPU control, reports, sign-ins and mail actions.

Shared by the tray app, the headless `serve` command and the dashboard API.
"""
from __future__ import annotations

import json
import logging
import secrets as pysecrets
import smtplib
import threading
import time
from datetime import datetime, timedelta, timezone

from . import health, report, runtime, updates
from .classifier import OllamaClassifier
from .config import MailboxConfig
from .db import Database
from .engine import run_mailbox
from .models import Message
from .notify import Notifier
from .providers import make_provider, outlook_auth
from .vault import SecretStore

log = logging.getLogger(__name__)
VERSION = "1.1.0"
MAX_EVENTS = 1000
DISCORD_KEY = "discord_webhook"

SAMPLES = [
    ("Ad", "deals@shopmart.com", "ShopMart", "48 HOURS ONLY: 60% off everything",
     "Our biggest sale of the year starts now. Shop doorbusters, free shipping over $35. Unsubscribe here.",
     {"List-Unsubscribe": "<mailto:u@shopmart.com>"}, "ad"),
    ("One-time code", "account-security-noreply@accountprotection.microsoft.com", "Microsoft account",
     "Microsoft account security code", "Please use the following security code for your account: 482913.",
     {}, "code"),
    ("Shipping update", "auto-confirm@amazon.com", "Amazon.com", "Your Amazon.com order #112-4456 has shipped",
     "Your package is on the way. Track your package. Also check out today's deals!", {}, "shipping"),
    ("Personal", "sam.r@gmail.com", "Sam", "dinner saturday?",
     "hey, are we still on for dinner saturday? i can pick you up around 6", {}, "personal"),
]


class Service:
    def __init__(self, db: Database, vault: SecretStore, classifier=None, provider_factory=make_provider,
                 notifier: Notifier | None = None, smtp_factory=smtplib.SMTP):
        self.db = db
        self.vault = vault
        self.cfg = runtime.load_config(db, vault)
        self.classifier = classifier or OllamaClassifier(self.cfg.ollama_url, self.cfg.model, self.cfg.body_chars,
                                                         use_gpu=self.cfg.use_gpu)
        self.notifier = notifier or Notifier(lambda: self.vault.get(DISCORD_KEY, ""))
        self._factory = provider_factory
        self._smtp = smtp_factory
        self._providers: dict[str, object] = {}
        self._prov_lock = threading.Lock()
        self._run_lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.busy = False
        self.next_check: datetime | None = None
        self.signins: dict[str, dict] = {}
        self._scan_lock = threading.Lock()
        self._seq = 0
        self.scan: dict = {"id": 0, "running": False, "started_at": None, "finished_at": None, "mailbox": None,
                           "totals": {}, "events": []}
        self.last_summary: dict | None = None
        self._viewers: dict[str, object] = {}
        self.jobs: dict[str, object] = {}
        self.listeners: list = []  # callables run when status changes (tray icon)
        self.ai_probe = health.AIProbe(self.classifier)
        self.updater = updates.Updater(VERSION)
        self._load_update_info()

    # ---- config ----------------------------------------------------------
    def reload(self) -> None:
        """Re-read settings and mailboxes (after dashboard edits)."""
        self.cfg = runtime.load_config(self.db, self.vault)
        c = self.classifier
        for attr in ("model", "use_gpu", "body_chars"):
            if hasattr(c, attr):
                setattr(c, attr, getattr(self.cfg, attr))
        if hasattr(c, "url"):
            c.url = self.cfg.ollama_url.rstrip("/")
        with self._prov_lock:
            self._providers.clear()
            self._viewers.clear()
        self._changed()

    def _changed(self) -> None:
        for fn in list(self.listeners):
            try:
                fn()
            except Exception:
                log.debug("listener failed", exc_info=True)

    def mailbox(self, name: str) -> MailboxConfig:
        return self.cfg.mailbox(name)

    def provider(self, name: str):
        with self._prov_lock:
            if name not in self._providers:
                self._providers[name] = self._factory(self.cfg, self.cfg.mailbox(name), self.vault)
            return self._providers[name]

    provider_for = provider

    # ---- state -----------------------------------------------------------
    @property
    def paused(self) -> bool:
        return runtime.get_bool(self.db, "paused")

    def pause(self) -> None:
        self.db.set_setting("paused", "1")
        self._changed()

    def resume(self) -> None:
        self.db.set_setting("paused", "0")
        self.check_now()

    def check_now(self) -> None:
        self._wake.set()
        self._changed()

    def set_gpu(self, on: bool) -> None:
        self.db.set_setting("use_gpu", "1" if on else "0")
        self.cfg.use_gpu = on
        if hasattr(self.classifier, "use_gpu"):
            self.classifier.use_gpu = on
        if not on:
            self.free_gpu()  # reloads on CPU next time
        self._changed()

    def free_gpu(self) -> bool:
        return bool(getattr(self.classifier, "unload", lambda: False)())

    def problems(self, boxes: list[dict] | None = None, recheck: bool = False) -> list[dict]:
        if boxes is None:
            boxes = [{**m, "error": (self.db.last_run(m["name"]) or {}).get("error")} for m in self.db.mailboxes()]
        probs = health.problems(self.ai_probe.check(force=recheck), boxes, self.paused, self.db.preview_counts())
        info = self.updater.info or {}
        if info.get("available"):
            probs.append({"id": "update", "level": "tip", "title": f"Mail Cleaner {info.get('latest')} is available",
                          "detail": "Install it from Settings in one click. Your settings are kept.",
                          "fix": {"label": "See what's new", "view": "settings", "anchor": "updates"}})
        return probs

    def status(self) -> dict:
        boxes = []
        for m in self.db.mailboxes():
            last = self.db.last_run(m["name"])
            err = last["error"] if last else None
            boxes.append({**{k: m[k] for k in ("id", "name", "kind", "address", "dry_run", "enabled", "client_id")},
                          "last_run": last, "error": err})
        probs = self.problems(boxes)
        real = [p for p in probs if p["level"] == "problem"]
        use_gpu = runtime.get_bool(self.db, "use_gpu")
        state = ("paused" if self.paused else "error" if real else "cpu" if not use_gpu else "running")
        return {
            "state": state, "paused": self.paused, "busy": self.busy, "use_gpu": use_gpu, "version": VERSION,
            "next_check": self.next_check.isoformat() if self.next_check and not self.paused else None,
            "mailboxes": boxes, "counts": self.db.counts(),
            "unreviewed": sum(1 for a in self.db.allowlist() if not a["reviewed"]),
            "rules": len(self.db.rules()), "setup_needed": not self.db.mailboxes(),
            # New in 2.3: what's wrong, in words, for the toolbar alert and Home.
            "problems": probs, "problem_count": len(real),
        }

    def home(self, recheck: bool = False) -> dict:
        """Everything the Home page shows in one call."""
        st = self.status()
        if recheck:
            st["problems"] = self.problems(recheck=True)
        now = datetime.now(timezone.utc)
        since = (now - timedelta(days=15)).isoformat(timespec="seconds")
        daily = health.daily_series(self.db.daily_counts(since), 14)
        week = daily[-7:]
        return {
            "status": st, "ai": self.ai_probe.check(), "daily": daily,
            "today": daily[-1],
            "week": {k: sum(d[k] for d in week) for k in ("ads", "filed", "checked")},
            "recent": self.db.decisions(limit=6, actions=["quarantined", "would_quarantine", "filed", "would_file"]),
        }

    # ---- live scan -------------------------------------------------------
    def _event(self, event: dict) -> None:
        with self._scan_lock:
            self._seq += 1
            event = {**event, "seq": self._seq, "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "scan_id": self.scan["id"]}
            if event.get("kind") == "mailbox_start":
                self.scan["mailbox"] = event.get("mailbox")
            if event.get("kind") == "mailbox_done":
                for k, v in (event.get("counts") or {}).items():
                    self.scan["totals"][k] = self.scan["totals"].get(k, 0) + v
            self.scan["events"].append(event)
            if len(self.scan["events"]) > MAX_EVENTS:
                del self.scan["events"][: len(self.scan["events"]) - MAX_EVENTS]

    def _scan_begin(self) -> None:
        with self._scan_lock:
            self.scan = {"id": self.scan["id"] + 1, "running": True,
                         "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "finished_at": None, "mailbox": None, "totals": {}, "events": []}

    def _scan_end(self) -> None:
        t = self.scan["totals"]
        seen = t.get("seen", 0)
        moved = t.get("quarantined", 0) + t.get("filed", 0) + t.get("would_quarantine", 0) + t.get("would_file", 0)
        text = ("No new mail." if not seen else
                f"Done. {seen} new email{'s' if seen != 1 else ''} checked, {moved} moved or would be moved.")
        self._event({"kind": "scan_done", "totals": dict(t), "sentence": text})
        with self._scan_lock:
            self.scan["running"] = False
            self.scan["mailbox"] = None
            self.scan["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self.last_summary = {"finished_at": self.scan["finished_at"], "totals": dict(t), "sentence": text,
                                 "scan_id": self.scan["id"]}

    def scan_state(self, after: int = 0) -> dict:
        with self._scan_lock:
            info = {k: v for k, v in self.scan.items() if k != "events"}
            events = [e for e in self.scan["events"] if e["seq"] > after]
            return {"scan": info, "events": events, "last_summary": self.last_summary, "seq": self._seq}

    # ---- checking --------------------------------------------------------
    def interval_seconds(self) -> int:
        return max(1, int(runtime.get(self.db, "poll_minutes"))) * 60

    def run_mailbox(self, mb: MailboxConfig) -> dict | None:
        try:
            provider = self.provider(mb.name)
        except Exception as e:  # missing password, sign-in needed: shown on the Mailboxes page
            log.error("[%s] cannot connect: %s", mb.name, e)
            run_id = self.db.start_run(mb.name)
            self.db.finish_run(run_id, {}, f"Can't connect: {e}")
            self._event({"kind": "error", "mailbox": mb.name, "sentence": f"{mb.name}: can't connect. {e}"})
            return None
        try:
            return run_mailbox(provider, self.db, self.classifier, mb, self.cfg, notifier=self.notifier,
                               on_event=self._event)
        except Exception:
            with self._prov_lock:
                self._providers.pop(mb.name, None)  # rebuild the connection next time
            raise

    def run_all(self, only: str | None = None, force: bool = False) -> None:
        if self.paused and not force:
            return
        with self._run_lock:
            self.busy = True
            self._scan_begin()
            self._changed()
            try:
                self.cfg = runtime.load_config(self.db, self.vault)
                for mb in self.cfg.mailboxes:
                    if mb.enabled and (only is None or mb.name == only):
                        try:
                            self.run_mailbox(mb)
                        except Exception:
                            log.exception("[%s] unexpected failure", mb.name)
                self.notifier.flush()
                if runtime.get_bool(self.db, "unload_after_check"):
                    self.free_gpu()
            finally:
                self._scan_end()
                self.busy = False
                self._changed()

    def maybe_send_report(self, now: datetime | None = None) -> str | None:
        if report.due(self.db, now):
            err = report.send_report(self.db, self.vault, self.status(), smtp_factory=self._smtp, now=now)
            if err:
                log.warning("Weekly report not sent: %s", err)
                # don't retry every loop forever: try again next slot
                self.db.set_setting("last_report_at", (now or datetime.now(timezone.utc)).isoformat())
            return err or "sent"
        return None

    def loop(self) -> None:
        while not self._stop.is_set():
            if not self.paused:
                self.run_all()
            try:
                self.maybe_send_report()
            except Exception:
                log.exception("report check failed")
            try:
                self.maybe_check_updates()
            except Exception:
                log.exception("update check failed")
            wait = self.interval_seconds()
            self.next_check = datetime.now(timezone.utc) + timedelta(seconds=wait)
            self._changed()
            self._wake.wait(wait)
            self._wake.clear()

    # ---- updates (1.1) ---------------------------------------------------
    def _load_update_info(self) -> None:
        raw = runtime.get(self.db, "update_info")
        try:
            info = json.loads(raw) if raw else {}
        except ValueError:
            info = {}
        # A stored "available" from before an update was installed is stale once we're on that version.
        if info.get("latest") and not updates.newer(info["latest"], VERSION):
            info["available"] = False
        self.updater.info = info

    def check_updates(self) -> dict:
        info = self.updater.check()
        self.db.set_setting("update_info", json.dumps(info))
        self._changed()
        return info

    def maybe_check_updates(self) -> None:
        """Once a day. With automatic updates on, installs a new version between checks."""
        if not self.updater.due((self.updater.info or {}).get("checked_at")):
            return
        info = self.check_updates()
        if info.get("available") and runtime.get_bool(self.db, "auto_update") and self.updater.can_install()[0]:
            log.info("Installing update %s automatically", info.get("latest"))
            self.start_update()

    def start_update(self) -> dict:
        """Download and install in the background; the dashboard follows self.updater.state."""
        ok, why = self.updater.can_install()
        if not ok:
            raise updates.UpdateError(why)
        if self.updater.state.get("stage") in ("downloading", "installing"):
            return self.updater.state

        def work():
            updates.wait_quiet(self)
            try:
                self.updater.install()
            except updates.UpdateError as e:
                log.warning("Update not installed: %s", e)

        self.updater._set("downloading", "Starting the download", 0)
        threading.Thread(target=work, name="mailcleaner-update", daemon=True).start()
        return self.updater.state

    def update_status(self) -> dict:
        info = dict(self.updater.info or {})
        info["current"] = VERSION
        ok, why = self.updater.can_install()
        return {**info, "can_install": ok, "cannot_reason": why, "state": self.updater.state,
                "auto_update": runtime.get_bool(self.db, "auto_update")}

    def start(self) -> threading.Thread:
        self._thread = threading.Thread(target=self.loop, name="mailcleaner-poller", daemon=True)
        self._thread.start()
        return self._thread

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    # ---- mail actions used by the dashboard -----------------------------
    def not_junk(self, row: dict, scope: str = "address") -> None:
        if row["status"] == "quarantined":
            self.provider(row["mailbox"]).restore(row["message_id"])
            self.db.set_status(row["mailbox"], row["message_id"], "rescued")
        if row["sender"]:
            pattern = row["sender"] if scope == "address" else row["sender"].rsplit("@", 1)[-1]
            self.db.add_allow(pattern, "domain" if scope == "domain" else "address", "dashboard")

    def restore(self, row: dict) -> None:
        if row["status"] == "quarantined":
            self.provider(row["mailbox"]).restore(row["message_id"])
            self.db.set_status(row["mailbox"], row["message_id"], "restored")

    def quarantine(self, row: dict) -> None:
        if row["status"] not in ("quarantined", "trashed"):
            self.provider(row["mailbox"]).quarantine(row["message_id"])
            self.db.set_status(row["mailbox"], row["message_id"], "quarantined")

    def trash(self, row: dict) -> None:
        if row["status"] == "quarantined":
            self.provider(row["mailbox"]).trash(row["message_id"])
            self.db.set_status(row["mailbox"], row["message_id"], "trashed")

    def release_all(self, mailbox: str | None = None) -> dict:
        done, failed = 0, 0
        for row in self.db.quarantined(mailbox):
            try:
                self.provider(row["mailbox"]).restore(row["message_id"])
                self.db.set_status(row["mailbox"], row["message_id"], "restored")
                done += 1
            except Exception as e:
                log.warning("release failed for %s: %s", row["message_id"], e)
                failed += 1
        return {"released": done, "failed": failed}

    def apply_preview(self, mailbox: str) -> dict:
        moved = 0
        for row in self.db.decisions(limit=5000, mailbox=mailbox, actions=["would_quarantine", "would_file"],
                                     unacted=True):
            try:
                if row["action"] == "would_quarantine":
                    self.provider(mailbox).quarantine(row["message_id"])
                    self.db.set_status(mailbox, row["message_id"], "quarantined")
                else:
                    self.provider(mailbox).move_to_folder(row["message_id"], row["filed"] or "Filed")
                    self.db.set_status(mailbox, row["message_id"], "filed")
                moved += 1
            except Exception as e:  # deleted or moved since
                log.warning("apply preview skip %s: %s", row["message_id"], e)
                self.db.set_status(mailbox, row["message_id"], "moved")
        return {"moved": moved}

    # ---- mail viewer -----------------------------------------------------
    def viewer(self, name: str):
        """Connector used for browsing. Gmail gets its own IMAP connection so browsing and checks never queue."""
        mb = self.cfg.mailbox(name)
        if mb.kind == "gmail":
            raise NotImplementedError("Browsing isn't available for this connection type. "
                                      "Re-add the mailbox with an app password to browse it here.")
        if mb.kind == "outlook":
            return self.provider(name)
        with self._prov_lock:
            if name not in self._viewers:
                self._viewers[name] = self._factory(self.cfg, mb, self.vault)
            return self._viewers[name]

    def _folder(self, v, role: str) -> str | None:
        return next((f["id"] for f in v.list_folders() if f["role"] == role), None)

    def viewer_action(self, mailbox: str, msg_id: str, action: str, payload: dict | None = None) -> dict | None:
        """Do something to one email from the viewer and keep Mail Cleaner's log in step."""
        payload = payload or {}
        v = self.viewer(mailbox)
        row = self.db.decision_for(mailbox, msg_id)
        src = payload.get("from")
        if action == "read":
            v.mark_read(msg_id)
        elif action == "unread":
            v.mark_unread(msg_id)
        elif action == "star":
            v.star(msg_id)
        elif action == "unstar":
            v.unstar(msg_id)
        elif action == "move":
            to = payload.get("to")
            if not to or not src:
                raise ValueError("Choose a folder to move it to")
            roles = {f["id"]: (f["role"], f["name"]) for f in v.list_folders()}
            v.move_message(msg_id, src, to)
            if row:
                role, name = roles.get(to, ("custom", to))
                status = {"inbox": "rescued", "trash": "trashed", "quarantine": "quarantined"}.get(role, "filed")
                self.db.set_status(mailbox, msg_id, status, filed=name if status == "filed" else None)
        elif action == "quarantine":
            v.quarantine(msg_id)
            if not row:
                self.db.record_decision(mailbox, Message(
                    id=msg_id, mailbox=mailbox, sender=payload.get("sender", ""),
                    sender_name=payload.get("sender_name", ""), subject=payload.get("subject", ""),
                    received_at=datetime.now(timezone.utc), body_text=""), None, "quarantined", rule="you (dashboard)")
            else:
                self.db.set_status(mailbox, msg_id, "quarantined")
        elif action == "not-junk":
            v.restore(msg_id)
            sender = (row or {}).get("sender") or payload.get("sender")
            if row:
                self.db.set_status(mailbox, msg_id, "rescued")
            if sender:
                self.db.add_allow(sender, "address", "dashboard")
        elif action == "trash":
            trash = self._folder(v, "trash")
            if src and trash:
                v.move_message(msg_id, src, trash)
            else:
                v.trash(msg_id)
            if row:
                self.db.set_status(mailbox, msg_id, "trashed")
        else:
            raise ValueError("Unknown action")
        if hasattr(v, "_folder_cache"):
            v._folder_cache = None
        self._changed()
        return self.db.decision_for(mailbox, msg_id)

    # ---- apply a filter to existing mail ----------------------------------
    def current_job(self):
        """The newest preview (running or finished), so the dashboard can always find it again."""
        return self.jobs.get(getattr(self, "_last_job", None))

    def start_backfill(self, rule_id: int, wait: bool = False):
        from . import backfill
        for running in [j for j in self.jobs.values() if j.state in ("scanning", "applying")]:
            if running.thread is not None and running.thread.is_alive():
                err = RuntimeError(f"A preview of “{running.rule.get('name')}” is still running.")
                err.job_id = running.id
                raise err
            running.state, running.error = "error", "This preview stopped unexpectedly. Start it again."
        rule = self.db.rule(rule_id)
        if not rule:
            raise LookupError("No such filter")
        job = backfill.BackfillJob(pysecrets.token_urlsafe(8), rule)
        self.jobs = {k: v for k, v in self.jobs.items() if v.state in ("scanning", "applying", "ready")}
        self.jobs[job.id] = job
        self._last_job = job.id
        t = backfill.start(backfill.run_preview, self, job)
        if wait:
            t.join()
        return job

    def apply_backfill(self, job_id: str, wait: bool = False):
        from . import backfill
        job = self.jobs.get(job_id)
        if job is None:
            raise LookupError("That preview has expired. Preview again.")
        if job.state != "ready":
            raise RuntimeError("This preview isn't ready to apply.")
        job.state = "applying"
        t = backfill.start(backfill.run_apply, self, job)
        if wait:
            t.join()
        return job

    def job(self, job_id: str):
        return self.jobs.get(job_id)

    def bulk_action(self, mailbox: str, items: list[dict], action: str, payload: dict) -> dict:
        done, failed, errors = 0, 0, []
        for it in items[:500]:
            try:
                self.viewer_action(mailbox, str(it.get("id")), action, {**payload, **{
                    k: it.get(k, "") for k in ("sender", "sender_name", "subject")}})
                done += 1
            except Exception as e:
                failed += 1
                if len(errors) < 3:
                    errors.append(f"{(it.get('subject') or it.get('id'))[:60]}: {e}")
        return {"done": done, "failed": failed, "errors": errors}

    # ---- setup helpers ---------------------------------------------------
    def test_model(self) -> list[dict]:
        out = []
        for label, addr, name, subject, body, headers, expect in SAMPLES:
            msg = Message(id=label, mailbox="test", sender=addr, sender_name=name, subject=subject,
                          received_at=datetime.now(timezone.utc), body_text=body, headers=headers)
            t = time.time()
            v = self.classifier.classify(msg)
            out.append({"label": label, "expected": expect, "seconds": round(time.time() - t, 1),
                        "category": v.category if v else None, "confidence": v.confidence if v else None,
                        "reason": v.reason if v else "No answer. Is Ollama running and the model downloaded?",
                        "ok": bool(v) and (v.category == "ad") == (expect == "ad")})
        return out

    def outlook_signin_start(self, mailbox_name: str) -> dict:
        self.reload()
        mb = self.cfg.mailbox(mailbox_name)
        auth = outlook_auth(mb, self.vault)
        flow = auth.start_device_flow()
        flow_id = pysecrets.token_urlsafe(8)
        state = {"state": "waiting", "code": flow["user_code"], "url": flow["verification_uri"],
                 "expires_in": flow.get("expires_in", 900), "error": None, "mailbox": mailbox_name}
        self.signins[flow_id] = state

        def finish():
            try:
                auth.finish_device_flow(flow)
                state["state"] = "done"
                with self._prov_lock:
                    self._providers.pop(mailbox_name, None)
            except Exception as e:
                state.update(state="error", error=str(e))
            self._changed()

        threading.Thread(target=finish, daemon=True, name="outlook-signin").start()
        return {"id": flow_id, **state}

    def outlook_signin_poll(self, flow_id: str) -> dict | None:
        return self.signins.get(flow_id)
