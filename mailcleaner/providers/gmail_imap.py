"""Gmail connector over IMAP with an app password (no Google Cloud project needed).

Uses Gmail's IMAP extensions:
- X-GM-MSGID: a message id that stays the same in every folder (our message id).
- X-GM-LABELS: add/remove labels. Quarantine = add "Quarantine", remove \\Inbox.
- X-GM-RAW: Gmail search syntax, used to spot the Promotions tab as a hint.
Messages are fetched with BODY.PEEK so unread mail stays unread.
Never sends mail and never permanently deletes: "trash" moves to Gmail's Trash folder.
"""
from __future__ import annotations

import email
import email.policy
import imaplib
import logging
import re
import threading
from datetime import datetime, timezone
from email.utils import getaddresses, parseaddr

from ..classifier import html_to_text
from ..models import Message

log = logging.getLogger(__name__)

HOST = "imap.gmail.com"
BATCH = 100
BODY_BYTES = 300_000  # enough for the first couple of thousand characters of text

_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([^\s()]+)')


def quote(name: str) -> str:
    """Quote a mailbox or label name for an IMAP command."""
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def parse_labels(text: str) -> list[str]:
    """Parse the inside of X-GM-LABELS (...) into plain label names."""
    out = []
    for quoted, bare in _TOKEN.findall(text):
        out.append(bare if bare else re.sub(r"\\(.)", r"\1", quoted))
    return out


def parse_meta(line: bytes | str) -> dict:
    """Pull UID, X-GM-MSGID, X-GM-LABELS and INTERNALDATE out of one FETCH response line."""
    s = line.decode("utf-8", "replace") if isinstance(line, bytes) else line
    meta: dict = {}
    m = re.search(r"\bUID (\d+)", s)
    if m:
        meta["uid"] = m.group(1)
    m = re.search(r"X-GM-MSGID (\d+)", s)
    if m:
        meta["msgid"] = m.group(1)
    m = re.search(r"X-GM-LABELS \(((?:[^()\"]|\"(?:[^\"\\]|\\.)*\")*)\)", s)
    meta["labels"] = parse_labels(m.group(1)) if m else []
    m = re.search(r'INTERNALDATE "([^"]+)"', s)
    if m:
        try:
            meta["date"] = datetime.strptime(m.group(1), "%d-%b-%Y %H:%M:%S %z")
        except ValueError:
            pass
    return meta


def parse_list_line(line: bytes | str) -> tuple[set[str], str]:
    """Parse one LIST response line into (flags, mailbox name)."""
    s = line.decode("utf-8", "replace") if isinstance(line, bytes) else line
    m = re.match(r'\(([^)]*)\)\s+(?:"[^"]*"|NIL)\s+(.*)$', s)
    if not m:
        return set(), ""
    flags = {f.lower() for f in m.group(1).split()}
    name = m.group(2).strip()
    if name.startswith('"') and name.endswith('"'):
        name = re.sub(r"\\(.)", r"\1", name[1:-1])
    return flags, name


def parse_flags(line: bytes | str) -> set[str]:
    s = line.decode("utf-8", "replace") if isinstance(line, bytes) else line
    m = re.search(r"FLAGS \(([^)]*)\)", s)
    return {f.lower() for f in m.group(1).split()} if m else set()


def has_inbox(labels: list[str]) -> bool:
    return any(l.lower() == "\\inbox" for l in labels)


def parse_rfc822(raw: bytes, msgid: str, mailbox: str, labels: list[str], received: datetime | None) -> Message:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    headers = {}
    for k, v in msg.items():
        try:
            headers[k] = str(v)
        except Exception:
            headers[k] = ""
    name, addr = parseaddr(headers.get("From", ""))
    body = ""
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
        if part is not None:
            content = part.get_content()
            body = html_to_text(content) if part.get_content_subtype() == "html" else content
    except Exception as e:  # truncated or malformed MIME: classify on headers + subject
        log.debug("body parse failed for %s: %s", msgid, e)
    return Message(id=msgid, mailbox=mailbox, sender=addr or headers.get("From", ""), sender_name=name,
                   subject=headers.get("Subject", ""), received_at=received or datetime.now(timezone.utc),
                   body_text=(body or "").strip(), headers=headers, labels=list(labels))


class GmailImapProvider:
    def __init__(self, name: str, username: str, app_password: str, quarantine_name: str = "Quarantine",
                 connect=None):
        if not username or not app_password:
            raise RuntimeError("Gmail (IMAP) mailbox needs username and app_password in config.toml")
        self.name = name
        self.username = username
        self.app_password = app_password.replace(" ", "")  # Google shows it as 4 groups of 4
        self.quarantine_name = quarantine_name
        self._connect = connect or (lambda: imaplib.IMAP4_SSL(HOST, timeout=60))
        self._conn = None
        self._lock = threading.RLock()  # one IMAP connection, shared by poller and dashboard
        self._folders: dict[str, str] | None = None
        self._label_ready = False
        self._labels_made: set[str] = set()

    # -- connection --------------------------------------------------------
    def _open(self):
        conn = self._connect()
        try:
            conn.login(self.username, self.app_password)
        except imaplib.IMAP4.error as e:
            raise RuntimeError(f"Gmail login failed (check username and app password): {e}") from None
        return conn

    def _call(self, fn):
        """Run fn(conn) under the lock, reconnecting once if Gmail dropped the idle connection."""
        with self._lock:
            for attempt in (1, 2):
                try:
                    if self._conn is None:
                        self._conn = self._open()
                    return fn(self._conn)
                except (imaplib.IMAP4.abort, OSError) as e:
                    log.info("[%s] IMAP connection lost (%s), reconnecting", self.name, e)
                    try:
                        self._conn.logout()
                    except Exception:
                        pass
                    self._conn = None
                    if attempt == 2:
                        raise

    @staticmethod
    def _ok(result, what: str):
        typ, data = result
        if typ != "OK":
            raise RuntimeError(f"IMAP {what} failed: {data}")
        return data

    def _select(self, conn, folder: str, readonly: bool = True) -> int:
        data = self._ok(conn.select(quote(folder), readonly=readonly), f"SELECT {folder}")
        try:
            return int(data[0])
        except (TypeError, ValueError, IndexError):
            return 0

    def _search(self, conn, *criteria: str) -> list[str]:
        data = self._ok(conn.uid("SEARCH", *criteria), "SEARCH")
        return data[0].decode().split() if data and data[0] else []

    def _fetch_meta(self, conn, uids: list[str]) -> list[dict]:
        out = []
        for i in range(0, len(uids), BATCH):
            chunk = ",".join(uids[i:i + BATCH])
            data = self._ok(conn.uid("FETCH", chunk, "(UID X-GM-MSGID X-GM-LABELS INTERNALDATE)"), "FETCH")
            for item in data:
                line = item[0] if isinstance(item, tuple) else item
                if line:
                    meta = parse_meta(line)
                    if "uid" in meta and "msgid" in meta:
                        out.append(meta)
        return out

    def folders(self) -> dict[str, str]:
        """Find Gmail's special folders by their flags (names differ by language/region)."""
        if self._folders is None:
            def find(conn):
                found = {"all": "[Gmail]/All Mail", "trash": "[Gmail]/Trash", "sent": "[Gmail]/Sent Mail"}
                for line in self._ok(conn.list(), "LIST"):
                    flags, name = parse_list_line(line)
                    for key, flag in (("all", "\\all"), ("trash", "\\trash"), ("sent", "\\sent")):
                        if flag in flags:
                            found[key] = name
                return found
            self._folders = self._call(find)
        return self._folders

    def _ensure_label(self, conn) -> None:
        if self._label_ready:
            return
        typ, data = conn.create(quote(self.quarantine_name))
        if typ != "OK" and b"exist" not in b" ".join(d or b"" for d in data).lower():
            log.warning("[%s] could not create label %s: %s", self.name, self.quarantine_name, data)
        self._label_ready = True

    def _uid_in_all_mail(self, conn, msgid: str) -> str | None:
        self._select(conn, self.folders()["all"], readonly=False)
        uids = self._search(conn, "X-GM-MSGID", msgid)
        return uids[0] if uids else None

    # -- Provider interface ------------------------------------------------
    def list_inbox(self, since: datetime, skip=None):
        def scan(conn):
            self._select(conn, "INBOX")
            day = since.astimezone(timezone.utc).strftime("%d-%b-%Y")
            uids = self._search(conn, "SINCE", day)
            if not uids:
                return [], set()
            promo = set(self._search(conn, "X-GM-RAW", quote(f"category:promotions after:{since:%Y/%m/%d}")))
            return self._fetch_meta(conn, uids), promo

        metas, promo = self._call(scan)
        metas.sort(key=lambda m: m.get("date") or since, reverse=True)
        for meta in metas:
            if meta.get("date") and meta["date"] < since:
                continue
            if skip and skip(meta["msgid"]):
                continue
            raw = self._call(lambda conn: self._fetch_body(conn, meta["uid"]))
            if raw is None:
                continue
            labels = meta["labels"] + (["CATEGORY_PROMOTIONS"] if meta["uid"] in promo else [])
            yield parse_rfc822(raw, meta["msgid"], self.name, labels, meta.get("date"))

    def _fetch_body(self, conn, uid: str) -> bytes | None:
        self._select(conn, "INBOX")
        data = self._ok(conn.uid("FETCH", uid, f"(BODY.PEEK[]<0.{BODY_BYTES}>)"), "FETCH body")
        for item in data:
            if isinstance(item, tuple) and len(item) > 1:
                return item[1]
        return None  # moved out of the inbox since the scan

    def quarantine(self, message_id: str) -> None:
        def act(conn):
            self._ensure_label(conn)
            uid = self._uid_in_all_mail(conn, message_id)
            if uid is None:
                raise RuntimeError(f"message {message_id} not found")
            self._ok(conn.uid("STORE", uid, "+X-GM-LABELS", f"({quote(self.quarantine_name)})"), "add label")
            self._ok(conn.uid("STORE", uid, "-X-GM-LABELS", r"(\Inbox)"), "remove Inbox")
        self._call(act)

    def restore(self, message_id: str) -> None:
        def act(conn):
            uid = self._uid_in_all_mail(conn, message_id)
            if uid is None:
                raise RuntimeError(f"message {message_id} not found")
            self._ok(conn.uid("STORE", uid, "+X-GM-LABELS", r"(\Inbox)"), "add Inbox")
            self._ok(conn.uid("STORE", uid, "-X-GM-LABELS", f"({quote(self.quarantine_name)})"), "remove label")
        self._call(act)

    def trash(self, message_id: str) -> None:
        def act(conn):
            uid = self._uid_in_all_mail(conn, message_id)
            if uid is None:
                return  # already gone
            self._ok(conn.uid("MOVE", uid, quote(self.folders()["trash"])), "MOVE to Trash")
        self._call(act)

    def quarantine_ids(self) -> set[str]:
        def scan(conn):
            self._ensure_label(conn)
            if self._select(conn, self.quarantine_name) == 0:
                return set()
            metas = self._fetch_meta(conn, self._search(conn, "ALL"))
            return {m["msgid"] for m in metas if not has_inbox(m["labels"])}
        return self._call(scan)

    def location(self, message_id: str) -> str | None:
        def find(conn):
            self._select(conn, self.folders()["all"])
            uids = self._search(conn, "X-GM-MSGID", message_id)
            if uids:
                metas = self._fetch_meta(conn, uids[:1])
                labels = metas[0]["labels"] if metas else []
                if has_inbox(labels):
                    return "inbox"
                if any(l.lower() == self.quarantine_name.lower() for l in labels):
                    return "quarantine"
                return "other"
            self._select(conn, self.folders()["trash"])
            return "other" if self._search(conn, "X-GM-MSGID", message_id) else None
        return self._call(find)

    def sent_recipients(self, limit: int = 1000) -> set[str]:
        def scan(conn):
            if self._select(conn, self.folders()["sent"]) == 0:
                return set()
            uids = self._search(conn, "ALL")[-limit:]
            found: set[str] = set()
            for i in range(0, len(uids), BATCH):
                chunk = ",".join(uids[i:i + BATCH])
                data = self._ok(conn.uid("FETCH", chunk, "(BODY.PEEK[HEADER.FIELDS (TO CC)])"), "FETCH sent")
                for item in data:
                    if isinstance(item, tuple) and len(item) > 1:
                        hdr = email.message_from_bytes(item[1], policy=email.policy.compat32)
                        values = (hdr.get_all("To") or []) + (hdr.get_all("Cc") or [])
                        found.update(a.lower() for _, a in getaddresses([str(v) for v in values]) if a)
            return found
        return self._call(scan)

    # -- v2 filter actions -------------------------------------------------
    def _ensure_named_label(self, conn, name: str) -> None:
        if name in self._labels_made or name.lower() == self.quarantine_name.lower():
            return
        typ, data = conn.create(quote(name))
        if typ != "OK" and b"exist" not in b" ".join(d or b"" for d in data).lower():
            raise RuntimeError(f"could not create label {name}: {data}")
        self._labels_made.add(name)

    def _uid_or_fail(self, conn, message_id: str) -> str:
        uid = self._uid_in_all_mail(conn, message_id)
        if uid is None:
            raise RuntimeError(f"message {message_id} not found")
        return uid

    def is_read(self, message_id: str) -> bool | None:
        def check(conn):
            self._select(conn, self.folders()["all"])
            uids = self._search(conn, "X-GM-MSGID", message_id)
            if not uids:
                return None
            data = self._ok(conn.uid("FETCH", uids[0], "(UID FLAGS)"), "FETCH flags")
            line = data[0][0] if data and isinstance(data[0], tuple) else (data[0] if data else b"")
            return "\\seen" in parse_flags(line or b"")
        return self._call(check)

    def mark_read(self, message_id: str) -> None:
        def act(conn):
            self._ok(conn.uid("STORE", self._uid_or_fail(conn, message_id), "+FLAGS", r"(\Seen)"), "mark read")
        self._call(act)

    def star(self, message_id: str) -> None:
        def act(conn):
            self._ok(conn.uid("STORE", self._uid_or_fail(conn, message_id), "+FLAGS", r"(\Flagged)"), "star")
        self._call(act)

    def move_to_folder(self, message_id: str, folder: str) -> None:
        def act(conn):
            self._ensure_named_label(conn, folder)
            uid = self._uid_or_fail(conn, message_id)
            self._ok(conn.uid("STORE", uid, "+X-GM-LABELS", f"({quote(folder)})"), "add label")
            self._ok(conn.uid("STORE", uid, "-X-GM-LABELS", r"(\Inbox)"), "remove Inbox")
        self._call(act)

    # -- v2.1 mail viewer --------------------------------------------------
    FOLDER_ORDER = ("inbox", "quarantine", "starred", "important", "sent", "drafts", "archive", "spam", "trash")
    ROLE_FLAGS = (("\\sent", "sent"), ("\\drafts", "drafts"), ("\\trash", "trash"), ("\\junk", "spam"),
                  ("\\all", "archive"), ("\\flagged", "starred"), ("\\important", "important"))

    def list_folders(self) -> list[dict]:
        import time as _time
        cached = getattr(self, "_folder_cache", None)
        if cached and _time.time() - cached[0] < 60:
            return cached[1]

        def scan(conn):
            out = []
            for line in self._ok(conn.list(), "LIST"):
                flags, name = parse_list_line(line)
                if not name or "\\noselect" in flags or "\\nonexistent" in flags:
                    continue
                if name.upper() == "INBOX":
                    role = "inbox"
                elif name.lower() == self.quarantine_name.lower():
                    role = "quarantine"
                else:
                    role = next((r for f, r in self.ROLE_FLAGS if f in flags), "custom")
                unread = total = None
                typ, data = conn.status(quote(name), "(MESSAGES UNSEEN)")
                if typ == "OK" and data and data[0]:
                    st = data[0].decode("utf-8", "replace") if isinstance(data[0], bytes) else str(data[0])
                    m1, m2 = re.search(r"MESSAGES (\d+)", st), re.search(r"UNSEEN (\d+)", st)
                    total, unread = (int(m1.group(1)) if m1 else None), (int(m2.group(1)) if m2 else None)
                display = name.split("/", 1)[1] if name.startswith("[") and "/" in name else name
                out.append({"id": name, "name": "Inbox" if role == "inbox" else display, "role": role,
                            "unread": unread, "total": total})
            order = {r: i for i, r in enumerate(self.FOLDER_ORDER)}
            out.sort(key=lambda f: (order.get(f["role"], 99), f["name"].lower()))
            return out

        folders = self._call(scan)
        self._folder_cache = (_time.time(), folders)
        return folders

    def _roles(self) -> dict:
        return {f["id"]: f["role"] for f in self.list_folders()}

    @staticmethod
    def _records(data) -> list[tuple[str, bytes]]:
        """Group a FETCH response into (metadata text, literal bytes) per message."""
        out: list[list] = []
        for item in data:
            if isinstance(item, tuple):
                out.append([item[0].decode("utf-8", "replace"), item[1] or b""])
            elif isinstance(item, bytes) and item.strip():
                text = item.decode("utf-8", "replace")
                if out and not re.match(r"^\d+ \(", text):
                    out[-1][0] += " " + text
                else:
                    out.append([text, b""])
        return [(t, b) for t, b in out]

    def list_messages(self, folder_id: str, offset: int = 0, limit: int = 50, search: str | None = None) -> dict:
        def scan(conn):
            if self._select(conn, folder_id) == 0:
                return {"messages": [], "has_more": False}
            uids = (self._search(conn, "X-GM-RAW", quote(search)) if search else self._search(conn, "ALL"))
            uids = sorted(uids, key=int, reverse=True)
            page = uids[offset:offset + limit]
            if not page:
                return {"messages": [], "has_more": False}
            data = self._ok(conn.uid("FETCH", ",".join(page),
                                     "(UID X-GM-MSGID FLAGS INTERNALDATE BODYSTRUCTURE "
                                     "BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])"), "FETCH list")
            msgs = []
            for text, header in self._records(data):
                meta = parse_meta(text)
                if "msgid" not in meta:
                    continue
                flags = parse_flags(text)
                hdr = email.message_from_bytes(header, policy=email.policy.default)
                name, addr = parseaddr(str(hdr.get("From", "")))
                date = meta.get("date")
                msgs.append({"id": meta["msgid"], "sender": addr.lower(), "sender_name": name or addr,
                             "subject": str(hdr.get("Subject", "")), "date": date.isoformat() if date else None,
                             "unread": "\\seen" not in flags, "starred": "\\flagged" in flags,
                             "has_attachments": '"attachment"' in text.lower(), "preview": ""})
            msgs.sort(key=lambda m: m["date"] or "", reverse=True)
            return {"messages": msgs, "has_more": offset + limit < len(uids)}
        return self._call(scan)

    def get_message(self, message_id: str) -> dict:
        def fetch(conn):
            self._select(conn, self.folders()["all"])
            uids = self._search(conn, "X-GM-MSGID", message_id)
            if not uids:
                for special in (self.folders()["trash"], "[Gmail]/Spam"):
                    try:
                        self._select(conn, special)
                        uids = self._search(conn, "X-GM-MSGID", message_id)
                    except Exception:
                        uids = []
                    if uids:
                        break
            if not uids:
                raise LookupError("That email is gone. It may have been deleted or moved.")
            data = self._ok(conn.uid("FETCH", uids[0], "(UID FLAGS X-GM-LABELS BODY.PEEK[]<0.15000000>)"), "FETCH msg")
            recs = self._records(data)
            if not recs:
                raise LookupError("That email is gone.")
            text, raw = recs[0]
            flags = parse_flags(text)
            msg = email.message_from_bytes(raw, policy=email.policy.default)
            html = plain = None
            try:
                part = msg.get_body(preferencelist=("html",))
                html = part.get_content() if part is not None else None
                part = msg.get_body(preferencelist=("plain",))
                plain = part.get_content() if part is not None else None
            except Exception:
                pass
            atts = []
            try:
                for a in msg.iter_attachments():
                    payload = a.get_payload(decode=True) or b""
                    atts.append({"name": a.get_filename() or "attachment", "size": len(payload),
                                 "type": a.get_content_type()})
            except Exception:
                pass
            name, addr = parseaddr(str(msg.get("From", "")))
            meta = parse_meta(text)
            date = meta.get("date")
            return {"id": message_id, "subject": str(msg.get("Subject", "")), "sender": addr.lower(),
                    "sender_name": name or addr, "to": str(msg.get("To", "")), "cc": str(msg.get("Cc", "")),
                    "date": date.isoformat() if date else str(msg.get("Date", "")), "html": html, "text": plain,
                    "attachments": atts, "unread": "\\seen" not in flags, "starred": "\\flagged" in flags,
                    "web_url": f"https://mail.google.com/mail/u/0/#all/{int(message_id):x}"}
        return self._call(fetch)

    def mark_unread(self, message_id: str) -> None:
        def act(conn):
            self._ok(conn.uid("STORE", self._uid_or_fail(conn, message_id), "-FLAGS", r"(\Seen)"), "mark unread")
        self._call(act)

    def unstar(self, message_id: str) -> None:
        def act(conn):
            self._ok(conn.uid("STORE", self._uid_or_fail(conn, message_id), "-FLAGS", r"(\Flagged)"), "unstar")
        self._call(act)

    def move_message(self, message_id: str, from_folder: str, to_folder: str) -> None:
        """Gmail moves are label changes; Trash and Spam are real folders."""
        roles = self._roles()
        fr, to = roles.get(from_folder, "custom"), roles.get(to_folder, "custom")
        if from_folder == to_folder:
            return
        if to == "starred":
            return self.star(message_id)

        def act(conn):
            if fr in ("trash", "spam") or to in ("trash", "spam"):
                src = from_folder if fr in ("trash", "spam") else self.folders()["all"]
                self._select(conn, src, readonly=False)
                uids = self._search(conn, "X-GM-MSGID", message_id)
                if not uids:
                    raise LookupError("That email is gone.")
                self._ok(conn.uid("MOVE", uids[0], quote(to_folder)), "MOVE")
                return
            uid = self._uid_or_fail(conn, message_id)
            if to == "inbox":
                self._ok(conn.uid("STORE", uid, "+X-GM-LABELS", r"(\Inbox)"), "add Inbox")
            elif to not in ("archive", "important", "sent", "drafts"):
                self._ensure_named_label(conn, to_folder)
                self._ok(conn.uid("STORE", uid, "+X-GM-LABELS", f"({quote(to_folder)})"), "add label")
            if fr == "inbox":
                self._ok(conn.uid("STORE", uid, "-X-GM-LABELS", r"(\Inbox)"), "remove Inbox")
            elif fr in ("quarantine", "custom"):
                self._ok(conn.uid("STORE", uid, "-X-GM-LABELS", f"({quote(from_folder)})"), "remove label")
        self._call(act)
        self._folder_cache = None
