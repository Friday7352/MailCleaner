"""Discord webhook notifications for the "notify" filter action. Never includes email bodies."""
from __future__ import annotations

import logging
import threading
import time

import requests

log = logging.getLogger(__name__)

MAX_INDIVIDUAL = 10   # more than this in one run → one summary post for the rest
MIN_GAP_SECONDS = 2.0


class Notifier:
    def __init__(self, url_getter, post=requests.post, sleep=time.sleep):
        self._url = url_getter
        self._post = post
        self._sleep = sleep
        self._items: list[tuple[str, str, str, str]] = []
        self._lock = threading.Lock()

    def queue(self, mailbox: str, sender: str, subject: str, rule_name: str) -> None:
        with self._lock:
            self._items.append((mailbox, sender, subject, rule_name))

    def _send(self, content: str) -> bool:
        url = self._url()
        if not url:
            return False
        try:
            resp = self._post(url, json={"content": content[:1900], "username": "Mail Cleaner",
                                         "allowed_mentions": {"parse": []}}, timeout=15)
            if resp.status_code == 429:
                self._sleep(5)
                resp = self._post(url, json={"content": content[:1900], "username": "Mail Cleaner",
                                             "allowed_mentions": {"parse": []}}, timeout=15)
            return resp.status_code < 300
        except Exception as e:
            log.warning("Discord notification failed: %s", e)
            return False

    def flush(self) -> int:
        with self._lock:
            items, self._items = self._items, []
        if not items or not self._url():
            return 0
        sent = 0
        for i, (mailbox, sender, subject, rule) in enumerate(items[:MAX_INDIVIDUAL]):
            if i:
                self._sleep(MIN_GAP_SECONDS)
            if self._send(f"📬 **{rule}** · {mailbox}\nFrom: {sender}\nSubject: {subject}"):
                sent += 1
        rest = items[MAX_INDIVIDUAL:]
        if rest:
            self._sleep(MIN_GAP_SECONDS)
            lines = "\n".join(f"• {r} · {s}: {subj[:80]}" for _, s, subj, r in rest[:20])
            more = f"\n…and {len(rest) - 20} more" if len(rest) > 20 else ""
            if self._send(f"📬 {len(rest)} more filtered emails\n{lines}{more}"):
                sent += 1
        return sent

    def test(self) -> bool:
        return self._send("✅ Mail Cleaner test message. Filter notifications will show up here.")
