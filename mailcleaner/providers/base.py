"""The interface every mailbox connector implements."""
from __future__ import annotations

from datetime import datetime
from typing import Iterable, Protocol

from ..models import Message


class Provider(Protocol):
    name: str

    def list_inbox(self, since: datetime, skip=None) -> Iterable[Message]:
        """Messages currently in the inbox received at or after `since`.
        `skip(message_id) -> bool` lets the caller avoid downloading already-processed mail."""

    def quarantine(self, message_id: str) -> None:
        """Move a message out of the inbox into the Quarantine folder/label."""

    def restore(self, message_id: str) -> None:
        """Move a message from Quarantine back to the inbox."""

    def trash(self, message_id: str) -> None:
        """Move to Trash / Deleted Items (recoverable). Never a permanent delete."""

    def quarantine_ids(self) -> set[str]:
        """IDs of every message currently in Quarantine."""

    def location(self, message_id: str) -> str | None:
        """'inbox', 'quarantine', 'other', or None if the message no longer exists."""

    def sent_recipients(self, limit: int = 2000) -> set[str]:
        """Addresses this mailbox has sent mail to (To/Cc of recent sent items)."""

    # v2 filter actions
    def is_read(self, message_id: str) -> bool | None:
        """True once the message has been opened."""

    def mark_read(self, message_id: str) -> None:
        """Mark as read."""

    def star(self, message_id: str) -> None:
        """Star (Gmail) / flag (Outlook)."""

    def move_to_folder(self, message_id: str, folder: str) -> None:
        """Move out of the inbox into a folder/label, creating it if needed."""
