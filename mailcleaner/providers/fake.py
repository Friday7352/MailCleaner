"""In-memory provider used by tests and the dashboard demo."""
from __future__ import annotations

from datetime import datetime

from ..models import Message


class FakeProvider:
    def __init__(self, name: str = "fake", messages: list[Message] | None = None, sent: set[str] | None = None):
        self.name = name
        self.messages: dict[str, Message] = {}
        self.where: dict[str, str] = {}
        self.sent = sent or set()
        self.calls: list[tuple[str, str]] = []
        self.read: set[str] = set()
        self.starred: set[str] = set()
        for m in messages or []:
            self.add(m)

    def add(self, msg: Message, where: str = "inbox") -> None:
        self.messages[msg.id] = msg
        self.where[msg.id] = where

    def list_inbox(self, since: datetime, skip=None):
        return [m for i, m in self.messages.items()
                if self.where.get(i) == "inbox" and m.received_at >= since and not (skip and skip(i))]

    def quarantine(self, message_id):
        self.calls.append(("quarantine", message_id))
        self.where[message_id] = "quarantine"

    def restore(self, message_id):
        self.calls.append(("restore", message_id))
        self.where[message_id] = "inbox"

    def trash(self, message_id):
        self.calls.append(("trash", message_id))
        self.where[message_id] = "trash"

    def quarantine_ids(self):
        return {i for i, w in self.where.items() if w == "quarantine"}

    def location(self, message_id):
        w = self.where.get(message_id)
        if w is None:
            return None
        return w if w in ("inbox", "quarantine") else "other"

    def sent_recipients(self, limit=2000):
        return set(self.sent)

    def is_read(self, message_id):
        return message_id in self.read

    def mark_read(self, message_id):
        self.calls.append(("mark_read", message_id))
        self.read.add(message_id)

    def star(self, message_id):
        self.calls.append(("star", message_id))
        self.starred.add(message_id)

    def move_to_folder(self, message_id, folder):
        self.calls.append(("move", f"{message_id}:{folder}"))
        self.where[message_id] = f"folder:{folder}"

    # v2.1 viewer
    def _folder_of(self, mid):
        w = self.where.get(mid)
        return w.split(":", 1)[1] if w and w.startswith("folder:") else {"inbox": "INBOX", "quarantine": "Quarantine",
                                                                         "trash": "Trash"}.get(w, w)

    def list_folders(self):
        names = {"INBOX", "Quarantine", "Trash"} | {self._folder_of(m) for m in self.where}
        role = {"INBOX": "inbox", "Quarantine": "quarantine", "Trash": "trash"}
        out = []
        for n in sorted(names, key=lambda x: (x not in role, x)):
            ids = [m for m in self.where if self._folder_of(m) == n]
            out.append({"id": n, "name": "Inbox" if n == "INBOX" else n, "role": role.get(n, "custom"),
                        "unread": sum(1 for m in ids if m not in self.read), "total": len(ids)})
        return out

    def list_messages(self, folder_id, offset=0, limit=50, search=None):
        ids = [m for m in self.messages if self._folder_of(m) == folder_id]
        if search:
            ids = [m for m in ids if search.lower() in self.messages[m].subject.lower()]
        ids.sort(key=lambda m: self.messages[m].received_at, reverse=True)
        page = ids[offset:offset + limit]
        return {"messages": [{"id": m, "sender": self.messages[m].sender, "sender_name": self.messages[m].sender_name
                              or self.messages[m].sender, "subject": self.messages[m].subject,
                              "date": self.messages[m].received_at.isoformat(), "unread": m not in self.read,
                              "starred": m in self.starred, "has_attachments": False,
                              "preview": self.messages[m].body_text[:120]} for m in page],
                "has_more": offset + limit < len(ids)}

    def get_message(self, message_id):
        if message_id not in self.messages or self.where.get(message_id) is None:
            raise LookupError("That email is gone.")
        m = self.messages[message_id]
        return {"id": message_id, "subject": m.subject, "sender": m.sender, "sender_name": m.sender_name,
                "to": "me@example.com", "cc": "", "date": m.received_at.isoformat(),
                "html": m.headers.get("X-Fake-Html"), "text": m.body_text, "attachments": [],
                "unread": message_id not in self.read, "starred": message_id in self.starred,
                "web_url": f"https://mail.example/{message_id}"}

    def mark_unread(self, message_id):
        self.read.discard(message_id)

    def unstar(self, message_id):
        self.starred.discard(message_id)

    def move_message(self, message_id, from_folder, to_folder):
        if message_id not in self.messages:
            raise LookupError("That email is gone.")
        self.calls.append(("move_message", f"{message_id}:{from_folder}->{to_folder}"))
        self.where[message_id] = {"INBOX": "inbox", "Quarantine": "quarantine", "Trash": "trash"}.get(
            to_folder, f"folder:{to_folder}")
