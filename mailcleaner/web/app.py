"""Dashboard server: a JSON API under /api plus the single-page app in /static."""
from __future__ import annotations

import logging
import math
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import about, auth, backup, updates, explain, logview, mailhtml, migrate, paths, report, rules as rules_mod, runtime, winutil
from ..models import CATEGORIES
from ..providers import test_gmail_imap
from ..vault import app_password_key, token_cache_key

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
COOKIE = "mc_session"
REMEMBER_DAYS = 400
SESSION_KEY = "session_key"
VIEWS = ("activity", "quarantine", "preview", "filtered", "errors")


def create_app(service, log_dir: Path | None = None) -> FastAPI:
    log_dir = Path(log_dir) if log_dir else paths.log_dir()

    def service_version() -> str:
        from ..service import VERSION
        return VERSION
    db, vault = service.db, service.vault
    app = FastAPI(title="Mail Cleaner", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    # ---- helpers ---------------------------------------------------------
    def password_set() -> bool:
        return bool(vault.get(migrate.PASSWORD_KEY))

    def is_local(request: Request) -> bool:
        host = request.client.host if request.client else ""
        return host in ("127.0.0.1", "::1", "localhost")

    def session_ok(request: Request) -> bool:
        return auth.check_session(vault.get(SESSION_KEY, ""), request.cookies.get(COOKIE))

    def require_auth(request: Request):
        if not session_ok(request):
            raise HTTPException(401, "Sign in first")

    def set_cookie(resp: Response, remember: bool) -> None:
        # "Keep me signed in" = a long-lived cookie (400 days, the most browsers allow) that the middleware below
        # renews as you use the dashboard, so you stay signed in until you sign out or change the password.
        # Otherwise a browser-session cookie that also expires on the server after a day.
        # SameSite=Lax, not Strict: iPhone home-screen web apps and links opened from other apps don't send
        # Strict cookies on the first page load, which signed phones out. Lax still blocks cross-site POSTs.
        days = REMEMBER_DAYS if remember else 1
        resp.set_cookie(COOKIE, auth.make_session(vault.get(SESSION_KEY), days),
                        max_age=days * 86400 if remember else None, expires=days * 86400 if remember else None,
                        httponly=True, samesite="lax", path="/")

    @app.middleware("http")
    async def renew_session(request: Request, call_next):
        response = await call_next(request)
        token = request.cookies.get(COOKIE)
        if token and request.url.path.startswith("/api/") and request.url.path != "/api/logout":
            expires = auth.session_expires(vault.get(SESSION_KEY, ""), token)
            now = time.time()
            # A remembered session (more than a day left) issued over a day ago: renew it for another 400 days.
            if expires and expires - now > 86400 and expires - now < (REMEMBER_DAYS - 1) * 86400 \
                    and "set-cookie" not in response.headers:
                set_cookie(response, True)
        return response

    def row_or_404(row_id: int) -> dict:
        row = db.decision(row_id)
        if not row:
            raise HTTPException(404, "That email isn't in the log anymore")
        return row

    def decision_sentence(r: dict) -> str:
        """Plain-English line for a logged decision (Activity, viewer banner)."""
        action = r.get("action")
        if action == "error":
            return explain.sentence("error")
        tags = [t for t in (r.get("tags") or "").split(",") if t] if isinstance(r.get("tags"), str) else r.get("tags")
        if action in ("quarantined", "would_quarantine", "filed", "would_file"):
            outcome = action
        elif r.get("rule") and action == "kept":
            outcome = "waiting_read"
        else:
            outcome = {"allowlisted": "kept_allowlist", "contact": "kept_contact"}.get(action, "kept")
        text = explain.sentence(outcome, r.get("category"), r.get("confidence"), r.get("rule") or
                                ("Ads go to Quarantine" if "quarantine" in (action or "") else None), r.get("filed"),
                                tags=tags)
        status = r.get("status")
        if status == "rescued":
            text += " You moved it back to your inbox."
        elif status == "trashed":
            text += " It's now in Trash."
        elif status == "filed" and outcome.startswith("waiting"):
            text = explain.sentence("filed", r.get("category"), r.get("confidence"), r.get("rule"), r.get("filed"),
                                    tags=tags)
        return text

    def fail(e: Exception, what: str):
        log.warning("%s failed: %s", what, e)
        raise HTTPException(502, f"{what} didn't work: {e}")

    @app.middleware("http")
    async def same_origin(request: Request, call_next):
        if request.method in ("POST", "PUT", "DELETE"):
            origin = request.headers.get("origin") or request.headers.get("referer")
            if origin and urlparse(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "Cross-site request blocked"}, status_code=403)
        return await call_next(request)

    # ---- page ------------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    # ---- session ---------------------------------------------------------
    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return FileResponse(STATIC / "icon-192.png", media_type="image/png")

    @app.get("/api/session")
    def session(request: Request):
        return {"authenticated": session_ok(request), "password_set": password_set(), "local": is_local(request),
                "version": service.status()["version"]}

    @app.post("/api/setup/password")
    def setup_password(request: Request, response: Response, body: dict = Body(...)):
        if password_set():
            raise HTTPException(409, "A password is already set. Sign in instead.")
        if not is_local(request):
            raise HTTPException(403, "Finish setup on the server itself first.")
        pw = str(body.get("password", ""))
        if len(pw) < 6:
            raise HTTPException(400, "Use at least 6 characters.")
        vault.set(migrate.PASSWORD_KEY, auth.hash_password(pw))
        set_cookie(response, True)
        return {"ok": True}

    @app.post("/api/login")
    def login(response: Response, body: dict = Body(...)):
        if not auth.verify_password(str(body.get("password", "")), vault.get(migrate.PASSWORD_KEY)):
            time.sleep(0.6)
            raise HTTPException(401, "That password isn't right.")
        set_cookie(response, bool(body.get("remember", True)))
        return {"ok": True}

    @app.post("/api/logout")
    def logout(response: Response):
        response.delete_cookie(COOKIE)
        return {"ok": True}

    A = [Depends(require_auth)]

    # ---- status / control -----------------------------------------------
    @app.get("/api/status", dependencies=A)
    def status():
        return service.status()

    @app.post("/api/control", dependencies=A)
    def control(body: dict = Body(...)):
        action = body.get("action")
        if action == "pause":
            service.pause()
        elif action == "resume":
            service.resume()
        elif action == "check":
            service.check_now()
        elif action in ("gpu_on", "gpu_off"):
            service.set_gpu(action == "gpu_on")
        elif action == "free_gpu":
            return {"ok": service.free_gpu()}
        else:
            raise HTTPException(400, "Unknown action")
        return service.status()

    @app.get("/api/scan", dependencies=A)
    def scan(after: int = 0):
        return service.scan_state(after)

    # ---- messages --------------------------------------------------------
    @app.get("/api/messages", dependencies=A)
    def messages(view: str = "activity", mailbox: str = "", q: str = "", offset: int = 0, limit: int = 100):
        if view not in VIEWS:
            raise HTTPException(400, "Unknown view")
        kw = dict(limit=min(limit, 500), offset=max(offset, 0), mailbox=mailbox or None, search=q.strip() or None)
        if view == "quarantine":
            rows = db.decisions(status="quarantined", **kw)
        elif view == "preview":
            rows = db.decisions(actions=["would_quarantine", "would_file"], unacted=True, **kw)
        elif view == "filtered":
            rows = db.decisions(filed_only=True, **kw)
        elif view == "errors":
            rows = db.decisions(action="error", **kw)
        else:
            rows = db.decisions(**kw)
        retention = int(runtime.get(db, "retention_days"))
        for r in rows:
            if r.get("status") == "quarantined" and r.get("acted_at"):
                left = timedelta(days=retention) - (datetime.now(timezone.utc) - datetime.fromisoformat(r["acted_at"]))
                r["trash_in_days"] = max(0, math.ceil(left.total_seconds() / 86400))
            r["tags"] = [t for t in (r.get("tags") or "").split(",") if t]
            r["sentence"] = decision_sentence(r)
        return {"rows": rows, "view": view}

    @app.post("/api/messages/{row_id}/{action}", dependencies=A)
    def message_action(row_id: int, action: str):
        row = row_or_404(row_id)
        try:
            if action == "not-junk":
                service.not_junk(row, "address")
            elif action == "keep-domain":
                service.not_junk(row, "domain")
            elif action == "restore":
                service.restore(row)
            elif action == "quarantine":
                service.quarantine(row)
            elif action == "trash":
                service.trash(row)
            else:
                raise HTTPException(400, "Unknown action")
        except HTTPException:
            raise
        except Exception as e:
            fail(e, "That action")
        return db.decision(row_id)

    @app.post("/api/quarantine/release-all", dependencies=A)
    def release_all(body: dict = Body(default={})):
        return service.release_all(body.get("mailbox") or None)

    @app.post("/api/preview/apply", dependencies=A)
    def apply_preview(body: dict = Body(...)):
        return service.apply_preview(str(body.get("mailbox", "")))

    # ---- mail viewer -----------------------------------------------------
    def mailbox_or_404(name: str) -> None:
        if not db.mailbox(name):
            raise HTTPException(404, "No such mailbox")

    def viewer_call(fn, what: str):
        try:
            return fn()
        except LookupError as e:
            raise HTTPException(404, str(e) or "That email is gone.")
        except NotImplementedError as e:
            raise HTTPException(400, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        except HTTPException:
            raise
        except Exception as e:
            log.warning("%s failed: %s", what, e)
            raise HTTPException(502, f"{what} didn't work: {e}. Try again.")

    def decision_brief(mailbox: str, msg_id: str) -> dict | None:
        r = db.decision_for(mailbox, msg_id)
        if not r:
            return None
        return {"id": r["id"], "category": r["category"], "confidence": r["confidence"], "action": r["action"],
                "status": r["status"], "rule": r.get("rule"), "filed": r.get("filed"), "sentence": decision_sentence(r)}

    @app.get("/api/mail/{mailbox}/folders", dependencies=A)
    def mail_folders(mailbox: str):
        mailbox_or_404(mailbox)
        folders = viewer_call(lambda: service.viewer(mailbox).list_folders(), "Loading folders")
        return {"folders": folders}

    @app.get("/api/mail/{mailbox}/messages", dependencies=A)
    def mail_messages(mailbox: str, folder: str, offset: int = 0, q: str = ""):
        mailbox_or_404(mailbox)
        res = viewer_call(lambda: service.viewer(mailbox).list_messages(folder, max(offset, 0), 50, q.strip() or None),
                          "Loading emails")
        for m in res["messages"]:
            m["decision"] = decision_brief(mailbox, m["id"])
        return res

    @app.get("/api/mail/{mailbox}/message", dependencies=A)
    def mail_message(mailbox: str, id: str, images: int = 0):
        mailbox_or_404(mailbox)
        msg = viewer_call(lambda: service.viewer(mailbox).get_message(id), "Opening the email")
        shown = mailhtml.render(msg.pop("html", None), msg.pop("text", None), images=bool(images))
        return {**msg, **shown, "images": bool(images), "decision": decision_brief(mailbox, id)}

    @app.post("/api/mail/{mailbox}/action", dependencies=A)
    def mail_action(mailbox: str, body: dict = Body(...)):
        mailbox_or_404(mailbox)
        msg_id, action = str(body.get("id") or ""), str(body.get("action") or "")
        if not msg_id:
            raise HTTPException(400, "Which email?")
        viewer_call(lambda: service.viewer_action(mailbox, msg_id, action, body), "That action")
        return {"ok": True, "decision": decision_brief(mailbox, msg_id)}

    @app.post("/api/mail/{mailbox}/bulk", dependencies=A)
    def mail_bulk(mailbox: str, body: dict = Body(...)):
        mailbox_or_404(mailbox)
        items = body.get("items") or []
        action = str(body.get("action") or "")
        if not items:
            raise HTTPException(400, "Select some emails first")
        if action not in ("read", "unread", "star", "unstar", "move", "quarantine", "not-junk", "trash"):
            raise HTTPException(400, "Unknown action")
        if action == "move" and not body.get("to"):
            raise HTTPException(400, "Choose a folder to move them to")
        return viewer_call(lambda: service.bulk_action(mailbox, items, action, {"from": body.get("from"),
                                                                                 "to": body.get("to")}), "That action")

    # ---- allowlist -------------------------------------------------------
    @app.get("/api/allowlist", dependencies=A)
    def allowlist():
        return db.allowlist()

    @app.post("/api/allowlist", dependencies=A)
    def allow_add(body: dict = Body(...)):
        pattern = str(body.get("pattern", "")).strip()
        kind = "address" if "@" in pattern.strip("@") else "domain"
        try:
            db.add_allow(pattern, kind, "dashboard")
        except ValueError:
            raise HTTPException(400, "Enter an email address or a domain like store.com")
        return db.allowlist()

    @app.delete("/api/allowlist/{allow_id}", dependencies=A)
    def allow_delete(allow_id: int):
        db.remove_allow(allow_id)
        return db.allowlist()

    @app.post("/api/allowlist/{allow_id}/review", dependencies=A)
    def allow_review(allow_id: int):
        db.mark_reviewed(allow_id)
        return db.allowlist()

    # ---- filters ---------------------------------------------------------
    def rules_payload():
        rows = db.rules()
        for r in rows:
            r["summary"] = rules_mod.describe(r)
        return {"rules": rows, "custom_types": db.custom_types(), "categories": list(CATEGORIES),
                "mailboxes": [m["name"] for m in db.mailboxes()], "pending": db.pending_count()}

    @app.get("/api/rules", dependencies=A)
    def rules():
        return rules_payload()

    @app.post("/api/rules", dependencies=A)
    def rule_save(body: dict = Body(...)):
        match = {k: str(v).strip() for k, v in (body.get("match") or {}).items()
                 if k in ("category", "tag", "sender", "mailbox") and str(v or "").strip()}
        if match.get("category") and match["category"] not in CATEGORIES:
            raise HTTPException(400, "Unknown email type")
        if match.get("tag") and match["tag"] not in db.custom_types():
            raise HTTPException(400, "That custom type doesn't exist yet")
        if not ({"category", "tag", "sender"} & set(match)):
            raise HTTPException(400, "Choose what kind of email this filter is for")
        actions = []
        for a in body.get("actions") or []:
            kind = a.get("type")
            if kind not in rules_mod.ACTION_TYPES:
                continue
            if kind == "move":
                folder = re.sub(r"[\\\\\"]", "", str(a.get("folder", ""))).strip()
                if not folder or folder.lower() in ("inbox", "quarantine"):
                    raise HTTPException(400, "Give the folder a name (not Inbox or Quarantine)")
                actions.append({"type": "move", "folder": folder[:60]})
            else:
                actions.append({"type": kind})
        if not actions:
            raise HTTPException(400, "Choose at least one thing to do")
        if sum(a["type"] in rules_mod.MOVE_TYPES for a in actions) > 1:
            raise HTTPException(400, "A filter can move an email to one place only")
        timing = body.get("timing", "now")
        if timing not in rules_mod.TIMINGS:
            raise HTTPException(400, "Unknown timing")
        days = int(body.get("days") or 0)
        if timing == "days" and not 1 <= days <= 365:
            raise HTTPException(400, "Days must be between 1 and 365")
        rule = {"id": body.get("id"), "name": str(body.get("name") or "").strip()[:80] or "New filter",
                "enabled": bool(body.get("enabled", True)), "match": match, "timing": timing, "days": days,
                "actions": actions}
        existing = db.rule(int(rule["id"])) if rule["id"] else None
        if existing and existing.get("builtin"):  # built-in ads rule: only on/off and name are editable
            rule.update(match=existing["match"], actions=existing["actions"], timing="now", days=0)
        db.save_rule(rule)
        return rules_payload()

    @app.post("/api/rules/{rule_id}/toggle", dependencies=A)
    def rule_toggle(rule_id: int, body: dict = Body(...)):
        rule = db.rule(rule_id)
        if not rule:
            raise HTTPException(404, "No such filter")
        rule["enabled"] = bool(body.get("enabled"))
        db.save_rule(rule)
        return rules_payload()

    @app.delete("/api/rules/{rule_id}", dependencies=A)
    def rule_delete(rule_id: int):
        db.delete_rule(rule_id)
        return rules_payload()

    @app.post("/api/rules/reorder", dependencies=A)
    def rule_reorder(body: dict = Body(...)):
        db.reorder_rules([int(i) for i in body.get("ids", [])])
        return rules_payload()

    @app.post("/api/rules/{rule_id}/preview", dependencies=A)
    def rule_preview(rule_id: int):
        try:
            return service.start_backfill(rule_id).to_dict()
        except RuntimeError as e:
            raise HTTPException(409, {"message": str(e), "job_id": getattr(e, "job_id", None)})
        except LookupError as e:
            raise HTTPException(404, str(e))

    @app.get("/api/jobs/current", dependencies=A)
    def job_current():
        job = service.current_job()
        if job is None:
            raise HTTPException(404, "No preview yet")
        return job.to_dict()

    @app.get("/api/jobs/{job_id}", dependencies=A)
    def job_get(job_id: str):
        job = service.job(job_id)
        if job is None:
            raise HTTPException(404, "That preview has expired. Preview again.")
        return job.to_dict()

    @app.post("/api/jobs/{job_id}/apply", dependencies=A)
    def job_apply(job_id: str):
        try:
            return service.apply_backfill(job_id).to_dict()
        except LookupError as e:
            raise HTTPException(404, str(e))
        except RuntimeError as e:
            raise HTTPException(409, str(e))

    @app.post("/api/jobs/{job_id}/cancel", dependencies=A)
    def job_cancel(job_id: str):
        job = service.job(job_id)
        if job is None:
            raise HTTPException(404, "That preview has expired.")
        job.cancelled = True
        if job.state == "ready":  # nothing running: discard the preview now
            job.state = "cancelled"
        return job.to_dict()

    @app.post("/api/types", dependencies=A)
    def type_save(body: dict = Body(...)):
        name = re.sub(r"[^a-z0-9 _-]", "", str(body.get("name", "")).lower()).strip()[:40]
        try:
            db.save_custom_type(name, str(body.get("description", ""))[:300])
        except ValueError as e:
            raise HTTPException(400, str(e))
        return rules_payload()

    @app.delete("/api/types/{name}", dependencies=A)
    def type_delete(name: str):
        if any((r["match"] or {}).get("tag") == name for r in db.rules()):
            raise HTTPException(409, "A filter still uses this type. Change or delete that filter first.")
        db.delete_custom_type(name)
        return rules_payload()

    # ---- mailboxes -------------------------------------------------------
    def unique_name(base: str) -> str:
        names = {m["name"] for m in db.mailboxes()}
        if base not in names:
            return base
        n = 2
        while f"{base}-{n}" in names:
            n += 1
        return f"{base}-{n}"

    @app.get("/api/mailboxes", dependencies=A)
    def mailboxes():
        out = service.status()["mailboxes"]
        for m in out:
            m["has_password"] = bool(vault.get(app_password_key(m["name"])))
            m["signed_in"] = bool(vault.get(token_cache_key(m["name"])))
        return out

    @app.post("/api/mailboxes", dependencies=A)
    def mailbox_add(body: dict = Body(...)):
        kind = body.get("kind")
        if kind == "gmail_imap":
            address = str(body.get("address", "")).strip()
            pw = str(body.get("app_password", "")).replace(" ", "")
            if "@" not in address or len(pw) < 16:
                raise HTTPException(400, "Enter your Gmail address and the 16-character app password.")
            try:
                test_gmail_imap(address, pw)
            except Exception as e:
                raise HTTPException(400, f"Gmail didn't accept that: {e}")
            name = unique_name(str(body.get("name") or "gmail").strip().lower())
            db.add_mailbox(name=name, kind=kind, address=address, dry_run=True)
            vault.set(app_password_key(name), pw)
        elif kind == "outlook":
            client_id = str(body.get("client_id", "")).strip()
            if not re.fullmatch(r"[0-9a-fA-F-]{36}", client_id):
                raise HTTPException(400, "Paste the Application (client) ID from Azure. It looks like 1a2b3c4d-....")
            name = unique_name(str(body.get("name") or "hotmail").strip().lower())
            db.add_mailbox(name=name, kind=kind, address=str(body.get("address", "")).strip(), client_id=client_id,
                           dry_run=True)
        else:
            raise HTTPException(400, "Choose Gmail or Hotmail")
        service.reload()
        return {"name": name, "mailboxes": mailboxes()}

    @app.put("/api/mailboxes/{mailbox_id}", dependencies=A)
    def mailbox_update(mailbox_id: int, body: dict = Body(...)):
        row = next((m for m in db.mailboxes() if m["id"] == mailbox_id), None)
        if not row:
            raise HTTPException(404, "No such mailbox")
        fields = {k: body[k] for k in ("dry_run", "enabled") if k in body}
        if "client_id" in body and row["kind"] == "outlook":
            fields["client_id"] = str(body["client_id"]).strip()
        if body.get("app_password") and row["kind"] == "gmail_imap":
            pw = str(body["app_password"]).replace(" ", "")
            try:
                test_gmail_imap(row["address"], pw)
            except Exception as e:
                raise HTTPException(400, f"Gmail didn't accept that: {e}")
            vault.set(app_password_key(row["name"]), pw)
        db.update_mailbox(mailbox_id, **fields)
        service.reload()
        return mailboxes()

    @app.delete("/api/mailboxes/{mailbox_id}", dependencies=A)
    def mailbox_delete(mailbox_id: int):
        row = next((m for m in db.mailboxes() if m["id"] == mailbox_id), None)
        if row:
            db.delete_mailbox(mailbox_id)
            vault.delete(app_password_key(row["name"]))
            vault.delete(token_cache_key(row["name"]))
            service.reload()
        return mailboxes()

    @app.post("/api/mailboxes/{mailbox_id}/test", dependencies=A)
    def mailbox_test(mailbox_id: int):
        row = next((m for m in db.mailboxes() if m["id"] == mailbox_id), None)
        if not row:
            raise HTTPException(404, "No such mailbox")
        service.reload()
        try:
            loc = service.provider(row["name"]).quarantine_ids()
        except Exception as e:
            raise HTTPException(400, f"Can't connect: {e}")
        return {"ok": True, "in_quarantine_folder": len(loc)}

    @app.post("/api/mailboxes/{mailbox_id}/signin", dependencies=A)
    def mailbox_signin(mailbox_id: int):
        row = next((m for m in db.mailboxes() if m["id"] == mailbox_id), None)
        if not row or row["kind"] != "outlook":
            raise HTTPException(400, "Only Hotmail mailboxes use Microsoft sign-in")
        try:
            return service.outlook_signin_start(row["name"])
        except Exception as e:
            raise HTTPException(400, f"Couldn't start the Microsoft sign-in: {e}")

    @app.get("/api/signin/{flow_id}", dependencies=A)
    def signin_poll(flow_id: str):
        st = service.outlook_signin_poll(flow_id)
        if st is None:
            raise HTTPException(404, "That sign-in has expired. Start again.")
        return st

    # ---- settings --------------------------------------------------------
    @app.get("/api/settings", dependencies=A)
    def settings():
        s = runtime.all_settings(db)
        s.pop("last_report_at", None)
        return {**s, "discord_set": bool(vault.get("discord_webhook")), "start_at_login": winutil.start_at_login(),
                "models": service.classifier.list_models() if hasattr(service.classifier, "list_models") else [],
                "report_unavailable": report.unavailable_reason(db, vault),
                "last_report_at": runtime.get(db, "last_report_at")}

    @app.put("/api/settings", dependencies=A)
    def settings_save(body: dict = Body(...)):
        try:
            if "threshold" in body:
                db.set_setting("threshold", f"{min(0.99, max(0.5, float(body['threshold']))):.2f}")
            for key, lo, hi in (("poll_minutes", 1, 1440), ("retention_days", 1, 365), ("report_day", 0, 6)):
                if key in body:
                    db.set_setting(key, str(min(hi, max(lo, int(body[key])))))
        except (TypeError, ValueError):
            raise HTTPException(400, "Numbers only, please")
        if "report_time" in body:
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(body["report_time"])):
                raise HTTPException(400, "Time must look like 09:00")
            db.set_setting("report_time", body["report_time"])
        if body.get("model"):
            db.set_setting("model", str(body["model"]).strip())
        if body.get("ollama_url"):
            db.set_setting("ollama_url", str(body["ollama_url"]).strip())
        for key in ("unload_after_check", "report_enabled", "auto_update"):
            if key in body:
                db.set_setting(key, "1" if body[key] else "0")
        if "use_gpu" in body:
            service.set_gpu(bool(body["use_gpu"]))
        if "paused" in body:
            service.pause() if body["paused"] else service.resume()
        if "discord_webhook" in body:
            url = str(body["discord_webhook"] or "").strip()
            if url and not re.match(r"^https://(discord|discordapp)\.com/api/webhooks/", url):
                raise HTTPException(400, "That doesn't look like a Discord webhook link")
            vault.set("discord_webhook", url) if url else vault.delete("discord_webhook")
        if "start_at_login" in body:
            try:
                winutil.set_start_at_login(bool(body["start_at_login"]))
            except OSError as e:
                raise HTTPException(500, f"Couldn't change the startup setting: {e}")
        service.reload()
        return settings()

    @app.post("/api/settings/password", dependencies=A)
    def change_password(response: Response, body: dict = Body(...)):
        if not auth.verify_password(str(body.get("current", "")), vault.get(migrate.PASSWORD_KEY)):
            raise HTTPException(400, "Your current password isn't right.")
        new = str(body.get("new", ""))
        if len(new) < 6:
            raise HTTPException(400, "Use at least 6 characters.")
        vault.set(migrate.PASSWORD_KEY, auth.hash_password(new))
        vault.set(SESSION_KEY, auth.new_session_key())  # sign out every other browser
        set_cookie(response, True)
        return {"ok": True}

    @app.post("/api/test/model", dependencies=A)
    def test_model():
        return service.test_model()

    @app.post("/api/test/report", dependencies=A)
    def test_report():
        err = report.send_report(db, vault, service.status(), smtp_factory=service._smtp, mark_sent=False)
        if err:
            raise HTTPException(400, err)
        return {"ok": True}

    @app.post("/api/test/discord", dependencies=A)
    def test_discord():
        if not vault.get("discord_webhook"):
            raise HTTPException(400, "Save a Discord webhook link first")
        if not service.notifier.test():
            raise HTTPException(400, "Discord didn't accept the message. Check the webhook link.")
        return {"ok": True}

    # ---- runs and reports ------------------------------------------------
    @app.get("/api/runs", dependencies=A)
    def runs():
        return db.runs(100)

    # ---- home ------------------------------------------------------------
    @app.get("/api/home", dependencies=A)
    def home(recheck: bool = False):
        data = service.home(recheck=recheck)
        for r in data["recent"]:
            r["sentence"] = decision_sentence(r)
        return data

    # ---- about, phone access, what's new (2.3) ------------------------------
    @app.get("/api/about", dependencies=A)
    def about_info(request: Request):
        port = int(runtime.get(db, "dashboard_port") or 8765)
        urls = [f"http://{ip}:{port}" for ip in winutil.lan_addresses()]
        seen = runtime.get(db, "seen_version")
        return {"version": service_version(), "data_dir": str(paths.data_dir()), "log_dir": str(log_dir),
                "port": port, "lan_urls": urls, "firewall_open": winutil.firewall_open(),
                "allow_network": runtime.get_bool(db, "allow_network"),
                "opened_from": request.headers.get("host", ""),
                # Updating from before 2.3 there's no record yet; an existing setup (has mailboxes) still gets the note.
                "whats_new": (about.notes_since(seen)[:3] if seen else about.notes_since(None)[:1])
                if seen != service_version() else [],
                "show_whats_new": seen != service_version() and (bool(seen) or bool(db.mailboxes())),
                "changes": about.notes_since(None)}

    @app.post("/api/about/seen", dependencies=A)
    def about_seen():
        db.set_setting("seen_version", service_version())
        return {"ok": True}

    @app.get("/api/about/qr", dependencies=A)
    def about_qr(url: str):
        if not re.fullmatch(r"http://[\w.\-]+:\d{2,5}/?", url):
            raise HTTPException(400, "Not a dashboard address")
        svg = about.qr_svg(url)
        if not svg:
            raise HTTPException(404, "QR codes need the segno package")
        return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    # ---- updates (1.1) ----------------------------------------------------
    @app.get("/api/update", dependencies=A)
    def update_status():
        return service.update_status()

    @app.post("/api/update/check", dependencies=A)
    def update_check():
        service.check_updates()
        return service.update_status()

    @app.post("/api/update/install", dependencies=A)
    def update_install():
        try:
            service.start_update()
        except updates.UpdateError as e:
            raise HTTPException(400, str(e))
        return service.update_status()

    # ---- backup & restore (2.3) -----------------------------------------
    @app.get("/api/backup", dependencies=A)
    def backup_download():
        data = backup.export(db, service_version())
        name = f"Mail Cleaner backup {datetime.now().strftime('%Y-%m-%d')}.json"
        return JSONResponse(data, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                           "Cache-Control": "no-store"})

    @app.post("/api/backup/inspect", dependencies=A)
    def backup_inspect(body: dict = Body(...)):
        try:
            return backup.inspect(db, body)
        except backup.BackupError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/backup/restore", dependencies=A)
    def backup_restore(body: dict = Body(...)):
        try:
            result = backup.restore(db, body)
        except backup.BackupError as e:
            raise HTTPException(400, str(e))
        service.reload()
        return result

    # ---- logs ------------------------------------------------------------
    @app.get("/api/logs", dependencies=A)
    def logs(lines: int = 300, problems: bool = False):
        return logview.tail(log_dir, lines, problems)

    @app.get("/api/logs/download", dependencies=A)
    def logs_download():
        f = logview.log_file(log_dir)
        if not f.exists():
            raise HTTPException(404, "There's no log file yet")
        return FileResponse(f, media_type="text/plain; charset=utf-8", filename="mailcleaner.log",
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/reports", dependencies=A)
    def reports():
        now = datetime.now(timezone.utc)
        week = db.stats_since((now - timedelta(days=7)).isoformat(timespec="seconds"))
        month = db.stats_since((now - timedelta(days=30)).isoformat(timespec="seconds"))
        return {"week": week, "month": month, "filter_log": db.filter_log(50),
                "last_report_at": runtime.get(db, "last_report_at"),
                "report_unavailable": report.unavailable_reason(db, vault)}

    return app
