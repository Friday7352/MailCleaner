"""Hotmail / Outlook.com connector (Microsoft Graph, scope Mail.ReadWrite, no send, no permanent delete)."""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import requests

from ..classifier import html_to_text
from ..models import Message

log = logging.getLogger(__name__)

GRAPH = "https://graph.microsoft.com/v1.0"
AUTHORITY = "https://login.microsoftonline.com/consumers"  # personal Microsoft accounts (Hotmail/Outlook.com)
SCOPES = ["Mail.ReadWrite"]  # msal adds offline_access automatically
# ImmutableId keeps message ids stable when we move them between folders.
PREFER = 'IdType="ImmutableId", outlook.body-content-type="text"'
LIST_SELECT = "id,subject,from,receivedDateTime,body,internetMessageHeaders,inferenceClassification"
LIST_SELECT_NO_HEADERS = "id,subject,from,receivedDateTime,body,inferenceClassification"


class OutlookAuth:
    """MSAL sign-in for a personal Microsoft account.

    v2: the token cache is kept by `load`/`save` callables (the encrypted secret store).
    Passing only `token_path` keeps v1's plain-file behaviour.
    """

    def __init__(self, client_id: str, token_path: Path | None = None, load=None, save=None):
        import msal

        if not client_id:
            raise RuntimeError("This Hotmail mailbox needs its Azure client ID (Mailboxes page).")
        self.token_path = token_path
        self._load_fn, self._save_fn = load, save
        self.cache = msal.SerializableTokenCache()
        blob = None
        if load is not None:
            blob = load()
        elif token_path is not None and token_path.exists():
            blob = token_path.read_text(encoding="utf-8")
        if blob:
            self.cache.deserialize(blob)
        self.app = msal.PublicClientApplication(client_id, authority=AUTHORITY, token_cache=self.cache)

    def _save(self) -> None:
        if not self.cache.has_state_changed:
            return
        blob = self.cache.serialize()
        if self._save_fn is not None:
            self._save_fn(blob)
        elif self.token_path is not None:
            self.token_path.parent.mkdir(parents=True, exist_ok=True)
            self.token_path.write_text(blob, encoding="utf-8")
            try:
                os.chmod(self.token_path, 0o600)
            except OSError:
                pass

    def start_device_flow(self) -> dict:
        """Begin sign-in; returns MSAL's flow dict (user_code, verification_uri, message, expires_in)."""
        flow = self.app.initiate_device_flow(scopes=SCOPES)
        if "user_code" not in flow:
            raise RuntimeError(f"Could not start sign-in: {flow.get('error_description', flow)}")
        return flow

    def finish_device_flow(self, flow: dict) -> None:
        """Blocks until the person finishes signing in (or the code expires)."""
        result = self.app.acquire_token_by_device_flow(flow)
        if "access_token" not in result:
            raise RuntimeError(f"Sign-in failed: {result.get('error_description', result)}")
        self._save()

    def device_login(self) -> None:
        flow = self.start_device_flow()
        print(flow["message"])  # "To sign in, use a web browser to open ... and enter the code ..."
        self.finish_device_flow(flow)
        print("Hotmail sign-in saved.")

    def signed_in(self) -> bool:
        return bool(self.app.get_accounts())

    def token(self) -> str:
        accounts = self.app.get_accounts()
        result = self.app.acquire_token_silent(SCOPES, account=accounts[0]) if accounts else None
        if not result or "access_token" not in result:
            raise RuntimeError("Hotmail sign-in needed. Open Mailboxes in the dashboard and click Sign in.")
        self._save()
        return result["access_token"]


def authorize(client_id: str, token_path: Path) -> None:
    OutlookAuth(client_id, token_path).device_login()


def parse_message(item: dict, mailbox: str) -> Message:
    sender = (item.get("from") or {}).get("emailAddress", {})
    body = item.get("body") or {}
    text = body.get("content", "") or ""
    if body.get("contentType", "").lower() == "html":
        text = html_to_text(text)
    headers = {h["name"]: h["value"] for h in item.get("internetMessageHeaders") or []}
    labels = []
    if item.get("inferenceClassification") == "other":
        labels.append("OUTLOOK_OTHER")
    received = item.get("receivedDateTime")
    received_at = (datetime.fromisoformat(received.replace("Z", "+00:00")) if received
                   else datetime.now(timezone.utc))
    return Message(id=item["id"], mailbox=mailbox, sender=sender.get("address", ""),
                   sender_name=sender.get("name", ""), subject=item.get("subject") or "",
                   received_at=received_at, body_text=text.strip(), headers=headers, labels=labels)


class OutlookProvider:
    def __init__(self, name: str, client_id: str, token_path: Path | None, quarantine_name: str = "Quarantine",
                 auth: OutlookAuth | None = None, session: requests.Session | None = None):
        self.name = name
        self.quarantine_name = quarantine_name
        self.auth = auth or OutlookAuth(client_id, token_path)
        self.http = session or requests.Session()
        self._qid: str | None = None
        self._inbox_id: str | None = None
        self._folder_ids: dict[str, str] = {}
        # Shared by the poller thread and dashboard; serialise token refresh and folder lookups.
        self._lock = threading.RLock()
        self._with_headers = True

    # -- HTTP --------------------------------------------------------------
    def _request(self, method: str, url: str, prefer: str | None = None, **kwargs) -> requests.Response:
        if not url.startswith("http"):
            url = GRAPH + url
        for attempt in range(4):
            with self._lock:
                token = self.auth.token()
            headers = {"Authorization": f"Bearer {token}", "Prefer": prefer or PREFER}
            resp = self.http.request(method, url, headers=headers, timeout=60, **kwargs)
            if resp.status_code in (429, 503, 504) and attempt < 3:
                wait = int(resp.headers.get("Retry-After", 2 ** (attempt + 1)))
                log.info("[%s] Graph throttled, waiting %ss", self.name, wait)
                time.sleep(min(wait, 60))
                continue
            return resp
        return resp

    def _json(self, method: str, url: str, **kwargs) -> dict:
        resp = self._request(method, url, **kwargs)
        if resp.status_code == 404:
            raise LookupError("That email or folder is gone. It may have been deleted or moved.")
        resp.raise_for_status()
        return resp.json() if resp.content else {}

    def _paged(self, url: str, params: dict | None = None, limit: int | None = None):
        count = 0
        while url:
            data = self._json("GET", url, params=params)
            params = None  # nextLink already carries the query
            for item in data.get("value", []):
                yield item
                count += 1
                if limit and count >= limit:
                    return
            url = data.get("@odata.nextLink")

    @staticmethod
    def _mid(message_id: str) -> str:
        return quote(message_id, safe="")

    @property
    def quarantine_folder_id(self) -> str:
        with self._lock:
            return self._find_or_create_folder()

    def _find_or_create_folder(self) -> str:
        if self._qid is None:
            safe_name = self.quarantine_name.replace("'", "''")
            found = self._json("GET", "/me/mailFolders",
                               params={"$filter": f"displayName eq '{safe_name}'"}).get("value", [])
            if found:
                self._qid = found[0]["id"]
            else:
                self._qid = self._json("POST", "/me/mailFolders", json={"displayName": self.quarantine_name})["id"]
                log.info("[%s] created Outlook folder %s", self.name, self.quarantine_name)
        return self._qid

    @property
    def inbox_id(self) -> str:
        if self._inbox_id is None:
            self._inbox_id = self._json("GET", "/me/mailFolders/inbox", params={"$select": "id"})["id"]
        return self._inbox_id

    def _move(self, message_id: str, destination: str) -> None:
        self._json("POST", f"/me/messages/{self._mid(message_id)}/move", json={"destinationId": destination})

    # -- Provider interface ------------------------------------------------
    def list_inbox(self, since: datetime, skip=None):
        stamp = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        params = {"$filter": f"receivedDateTime ge {stamp}", "$orderby": "receivedDateTime desc",
                  "$top": "50", "$select": LIST_SELECT if self._with_headers else LIST_SELECT_NO_HEADERS}
        url = "/me/mailFolders/inbox/messages"
        if self._with_headers:
            # Some accounts reject internetMessageHeaders in list queries; fall back once and remember.
            probe = self._request("GET", url, params={**params, "$top": "1"})
            if probe.status_code == 400:
                log.info("[%s] Graph refused headers in list query; continuing without them", self.name)
                self._with_headers = False
                params["$select"] = LIST_SELECT_NO_HEADERS
        for item in self._paged(url, params):
            if skip and skip(item["id"]):
                continue
            yield parse_message(item, self.name)

    def quarantine(self, message_id: str) -> None:
        self._move(message_id, self.quarantine_folder_id)

    def restore(self, message_id: str) -> None:
        self._move(message_id, "inbox")

    def trash(self, message_id: str) -> None:
        self._move(message_id, "deleteditems")

    def quarantine_ids(self) -> set[str]:
        url = f"/me/mailFolders/{self.quarantine_folder_id}/messages"
        return {m["id"] for m in self._paged(url, {"$select": "id", "$top": "100"})}

    def location(self, message_id: str) -> str | None:
        resp = self._request("GET", f"/me/messages/{self._mid(message_id)}", params={"$select": "parentFolderId"})
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        parent = resp.json().get("parentFolderId")
        if parent == self.inbox_id:
            return "inbox"
        if parent == self.quarantine_folder_id:
            return "quarantine"
        return "other"

    def sent_recipients(self, limit: int = 2000) -> set[str]:
        out: set[str] = set()
        params = {"$select": "toRecipients,ccRecipients", "$top": "100"}
        for item in self._paged("/me/mailFolders/sentitems/messages", params, limit=limit):
            for r in (item.get("toRecipients") or []) + (item.get("ccRecipients") or []):
                addr = r.get("emailAddress", {}).get("address")
                if addr:
                    out.add(addr.lower())
        return out

    # -- v2 filter actions -------------------------------------------------
    def folder_id(self, name: str) -> str:
        """Top-level folder id by display name, created if missing."""
        key = name.lower()
        with self._lock:
            if key not in self._folder_ids:
                safe = name.replace("'", "''")
                found = self._json("GET", "/me/mailFolders", params={"$filter": f"displayName eq '{safe}'"}).get("value", [])
                self._folder_ids[key] = (found[0]["id"] if found else
                                         self._json("POST", "/me/mailFolders", json={"displayName": name})["id"])
            return self._folder_ids[key]

    def is_read(self, message_id: str) -> bool | None:
        resp = self._request("GET", f"/me/messages/{self._mid(message_id)}", params={"$select": "isRead"})
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return bool(resp.json().get("isRead"))

    def mark_read(self, message_id: str) -> None:
        self._json("PATCH", f"/me/messages/{self._mid(message_id)}", json={"isRead": True})

    def star(self, message_id: str) -> None:
        self._json("PATCH", f"/me/messages/{self._mid(message_id)}", json={"flag": {"flagStatus": "flagged"}})

    def move_to_folder(self, message_id: str, folder: str) -> None:
        self._move(message_id, self.folder_id(folder))

    # -- v2.1 mail viewer --------------------------------------------------
    WELL_KNOWN = (("inbox", "inbox"), ("sentitems", "sent"), ("drafts", "drafts"), ("archive", "archive"),
                  ("junkemail", "spam"), ("deleteditems", "trash"))
    FOLDER_ORDER = ("inbox", "quarantine", "sent", "drafts", "archive", "spam", "trash")
    HTML_PREFER = 'IdType="ImmutableId", outlook.body-content-type="html"'
    FOLDER_SELECT = "id,displayName,unreadItemCount,totalItemCount,childFolderCount"

    def _well_known_ids(self) -> dict:
        if getattr(self, "_wk", None) is None:
            wk = {}
            for name, role in self.WELL_KNOWN:
                try:
                    wk[self._json("GET", f"/me/mailFolders/{name}", params={"$select": "id"})["id"]] = role
                except Exception:
                    pass  # e.g. no Archive folder
            self._wk = wk
        return self._wk

    def list_folders(self) -> list[dict]:
        import time as _time
        cached = getattr(self, "_folder_cache", None)
        if cached and _time.time() - cached[0] < 60:
            return cached[1]
        wk = self._well_known_ids()
        out = []
        for f in self._paged("/me/mailFolders", {"$top": "100", "$select": self.FOLDER_SELECT}):
            role = wk.get(f["id"]) or ("quarantine" if f["displayName"].lower() == self.quarantine_name.lower()
                                       else "custom")
            out.append({"id": f["id"], "name": f["displayName"], "role": role,
                        "unread": f.get("unreadItemCount"), "total": f.get("totalItemCount")})
            if f.get("childFolderCount"):
                for c in self._paged(f"/me/mailFolders/{f['id']}/childFolders",
                                     {"$top": "100", "$select": self.FOLDER_SELECT}):
                    out.append({"id": c["id"], "name": f"{f['displayName']}/{c['displayName']}", "role": "custom",
                                "unread": c.get("unreadItemCount"), "total": c.get("totalItemCount")})
        order = {r: i for i, r in enumerate(self.FOLDER_ORDER)}
        out.sort(key=lambda f: (order.get(f["role"], 99), f["name"].lower()))
        self._folder_cache = (_time.time(), out)
        return out

    def list_messages(self, folder_id: str, offset: int = 0, limit: int = 50, search: str | None = None) -> dict:
        params = {"$top": str(limit), "$select": "id,subject,from,receivedDateTime,isRead,flag,hasAttachments,bodyPreview"}
        if search:
            params["$search"] = '"' + search.replace('"', "") + '"'
        else:
            params.update({"$skip": str(offset), "$orderby": "receivedDateTime desc"})
        data = self._json("GET", f"/me/mailFolders/{quote(folder_id, safe='')}/messages", params=params)
        msgs = []
        for m in data.get("value", []):
            sender = (m.get("from") or {}).get("emailAddress", {})
            msgs.append({"id": m["id"], "sender": (sender.get("address") or "").lower(),
                         "sender_name": sender.get("name") or sender.get("address") or "",
                         "subject": m.get("subject") or "", "date": m.get("receivedDateTime"),
                         "unread": not m.get("isRead", True),
                         "starred": (m.get("flag") or {}).get("flagStatus") == "flagged",
                         "has_attachments": bool(m.get("hasAttachments")),
                         "preview": (m.get("bodyPreview") or "")[:200]})
        return {"messages": msgs, "has_more": bool(data.get("@odata.nextLink")) and not search}

    def get_message(self, message_id: str) -> dict:
        sel = "id,subject,from,toRecipients,ccRecipients,receivedDateTime,body,isRead,flag,webLink,hasAttachments"
        resp = self._request("GET", f"/me/messages/{self._mid(message_id)}", prefer=self.HTML_PREFER,
                             params={"$select": sel})
        if resp.status_code == 404:
            raise LookupError("That email is gone. It may have been deleted or moved.")
        resp.raise_for_status()
        m = resp.json()
        body = m.get("body") or {}
        is_html = (body.get("contentType") or "").lower() == "html"
        atts = []
        if m.get("hasAttachments"):
            for a in self._paged(f"/me/messages/{self._mid(message_id)}/attachments",
                                 {"$select": "name,size,contentType,isInline"}):
                if not a.get("isInline"):
                    atts.append({"name": a.get("name") or "attachment", "size": a.get("size") or 0,
                                 "type": a.get("contentType") or ""})
        people = lambda key: ", ".join((r.get("emailAddress") or {}).get("address", "")  # noqa: E731
                                       for r in m.get(key) or [])
        sender = (m.get("from") or {}).get("emailAddress", {})
        return {"id": message_id, "subject": m.get("subject") or "", "sender": (sender.get("address") or "").lower(),
                "sender_name": sender.get("name") or "", "to": people("toRecipients"), "cc": people("ccRecipients"),
                "date": m.get("receivedDateTime"), "html": body.get("content") if is_html else None,
                "text": None if is_html else body.get("content"), "attachments": atts,
                "unread": not m.get("isRead", True), "starred": (m.get("flag") or {}).get("flagStatus") == "flagged",
                "web_url": m.get("webLink")}

    def mark_unread(self, message_id: str) -> None:
        self._json("PATCH", f"/me/messages/{self._mid(message_id)}", json={"isRead": False})

    def unstar(self, message_id: str) -> None:
        self._json("PATCH", f"/me/messages/{self._mid(message_id)}", json={"flag": {"flagStatus": "notFlagged"}})

    def move_message(self, message_id: str, from_folder: str, to_folder: str) -> None:
        if from_folder != to_folder:
            self._move(message_id, to_folder)
            self._folder_cache = None
