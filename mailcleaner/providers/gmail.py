"""Gmail connector (Gmail API, scope gmail.modify: read + label changes, no send, no permanent delete)."""
from __future__ import annotations

import base64
import logging
import os
import threading
from datetime import datetime, timezone
from email.utils import getaddresses, parseaddr
from pathlib import Path

from ..classifier import html_to_text
from ..models import Message

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]


def _save_token(creds, token_path: Path) -> None:
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    try:
        os.chmod(token_path, 0o600)
    except OSError:
        pass


def authorize(credentials_file: str, token_path: Path) -> None:
    """One-time interactive sign-in. Opens a browser on this machine."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(credentials_file, SCOPES)
    creds = flow.run_local_server(port=0, open_browser=True,
                                  authorization_prompt_message="Open this URL to sign in:\n{url}")
    _save_token(creds, token_path)
    print(f"Saved Gmail token to {token_path}")


def load_credentials(token_path: Path):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not token_path.exists():
        raise RuntimeError(f"No Gmail token at {token_path}. Run: python -m mailcleaner auth <mailbox>")
    creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            _save_token(creds, token_path)
        else:
            raise RuntimeError("Gmail token invalid. Re-run: python -m mailcleaner auth <mailbox>")
    return creds


def _b64(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _collect(part: dict, plain: list[str], html: list[str]) -> None:
    mime = part.get("mimeType", "")
    data = part.get("body", {}).get("data")
    if data and mime == "text/plain":
        plain.append(_b64(data))
    elif data and mime == "text/html":
        html.append(_b64(data))
    for sub in part.get("parts", []) or []:
        _collect(sub, plain, html)


def parse_message(raw: dict, mailbox: str) -> Message:
    payload = raw.get("payload", {})
    headers = {h["name"]: h["value"] for h in payload.get("headers", [])}
    lower = {k.lower(): v for k, v in headers.items()}
    plain, html = [], []
    _collect(payload, plain, html)
    body = "\n".join(plain).strip() or html_to_text("\n".join(html))
    name, addr = parseaddr(lower.get("from", ""))
    received = datetime.fromtimestamp(int(raw.get("internalDate", "0")) / 1000, tz=timezone.utc)
    return Message(id=raw["id"], mailbox=mailbox, sender=addr or lower.get("from", ""), sender_name=name,
                   subject=lower.get("subject", ""), received_at=received, body_text=body,
                   headers=headers, labels=list(raw.get("labelIds", [])))


class GmailProvider:
    def __init__(self, name: str, token_path: Path, quarantine_name: str = "Quarantine", service=None):
        self.name = name
        self.quarantine_name = quarantine_name
        if service is None:
            from googleapiclient.discovery import build
            service = build("gmail", "v1", credentials=load_credentials(token_path), cache_discovery=False)
        self.svc = service.users()
        self._qid: str | None = None
        # googleapiclient/httplib2 is not thread-safe; the poller and dashboard share this object.
        self._lock = threading.RLock()

    def _x(self, request):
        with self._lock:
            return request.execute()

    # -- helpers -----------------------------------------------------------
    def _list_ids(self, limit: int | None = None, **kwargs):
        token, count = None, 0
        while True:
            resp = self._x(self.svc.messages().list(userId="me", maxResults=100, pageToken=token, **kwargs))
            for m in resp.get("messages", []):
                yield m["id"]
                count += 1
                if limit and count >= limit:
                    return
            token = resp.get("nextPageToken")
            if not token:
                return

    @property
    def quarantine_label_id(self) -> str:
        with self._lock:
            return self._find_or_create_label()

    def _find_or_create_label(self) -> str:
        if self._qid is None:
            labels = self._x(self.svc.labels().list(userId="me")).get("labels", [])
            for lab in labels:
                if lab["name"].lower() == self.quarantine_name.lower():
                    self._qid = lab["id"]
                    break
            else:
                created = self._x(self.svc.labels().create(userId="me", body={
                    "name": self.quarantine_name, "labelListVisibility": "labelShow",
                    "messageListVisibility": "show"}))
                self._qid = created["id"]
                log.info("[%s] created Gmail label %s", self.name, self.quarantine_name)
        return self._qid

    def _modify(self, mid: str, add: list[str], remove: list[str]) -> None:
        self._x(self.svc.messages().modify(userId="me", id=mid,
                                           body={"addLabelIds": add, "removeLabelIds": remove}))

    # -- Provider interface ------------------------------------------------
    def list_inbox(self, since: datetime, skip=None):
        query = f"in:inbox after:{int(since.timestamp())}"
        for mid in self._list_ids(q=query):
            if skip and skip(mid):
                continue
            raw = self._x(self.svc.messages().get(userId="me", id=mid, format="full"))
            yield parse_message(raw, self.name)

    def quarantine(self, message_id: str) -> None:
        self._modify(message_id, [self.quarantine_label_id], ["INBOX"])

    def restore(self, message_id: str) -> None:
        self._modify(message_id, ["INBOX"], [self.quarantine_label_id])

    def trash(self, message_id: str) -> None:
        self._x(self.svc.messages().trash(userId="me", id=message_id))

    def quarantine_ids(self) -> set[str]:
        # Anything also back in the inbox counts as rescued, not quarantined.
        return set(self._list_ids(labelIds=[self.quarantine_label_id], q="-in:inbox"))

    def location(self, message_id: str) -> str | None:
        from googleapiclient.errors import HttpError
        try:
            raw = self._x(self.svc.messages().get(userId="me", id=message_id, format="minimal"))
        except HttpError as e:
            if e.resp.status == 404:
                return None
            raise
        labels = set(raw.get("labelIds", []))
        if "TRASH" in labels:
            return "other"
        if "INBOX" in labels:
            return "inbox"
        if self.quarantine_label_id in labels:
            return "quarantine"
        return "other"

    def sent_recipients(self, limit: int = 500) -> set[str]:
        out: set[str] = set()
        for mid in self._list_ids(limit=limit, q="in:sent"):
            raw = self._x(self.svc.messages().get(userId="me", id=mid, format="metadata",
                                                  metadataHeaders=["To", "Cc"]))
            values = [h["value"] for h in raw.get("payload", {}).get("headers", [])]
            out.update(a.lower() for _, a in getaddresses(values) if a)
        return out

    # -- v2 filter actions -------------------------------------------------
    def _label_id(self, name: str) -> str:
        cache = self.__dict__.setdefault("_label_ids", {})
        key = name.lower()
        with self._lock:
            if key not in cache:
                labels = self._x(self.svc.labels().list(userId="me")).get("labels", [])
                found = next((lab["id"] for lab in labels if lab["name"].lower() == key), None)
                cache[key] = found or self._x(self.svc.labels().create(userId="me", body={
                    "name": name, "labelListVisibility": "labelShow", "messageListVisibility": "show"}))["id"]
            return cache[key]

    def is_read(self, message_id: str) -> bool | None:
        from googleapiclient.errors import HttpError
        try:
            raw = self._x(self.svc.messages().get(userId="me", id=message_id, format="minimal"))
        except HttpError as e:
            if e.resp.status == 404:
                return None
            raise
        return "UNREAD" not in raw.get("labelIds", [])

    def mark_read(self, message_id: str) -> None:
        self._modify(message_id, [], ["UNREAD"])

    def star(self, message_id: str) -> None:
        self._modify(message_id, ["STARRED"], [])

    def move_to_folder(self, message_id: str, folder: str) -> None:
        self._modify(message_id, [self._label_id(folder)], ["INBOX"])
