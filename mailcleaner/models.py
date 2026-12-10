"""Provider-neutral data types."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parseaddr

CATEGORIES = ("ad", "code", "receipt", "shipping", "bill", "security", "personal", "other")


@dataclass
class Message:
    id: str
    mailbox: str
    sender: str
    sender_name: str
    subject: str
    received_at: datetime
    body_text: str
    headers: dict[str, str] = field(default_factory=dict)
    labels: list[str] = field(default_factory=list)


@dataclass
class Verdict:
    category: str
    confidence: float
    reason: str
    tags: list[str] = field(default_factory=list)  # v2: matching custom types


def bare_address(value: str) -> str:
    """Return the lowercased email address from any From-style string."""
    if not value:
        return ""
    _, addr = parseaddr(value)
    return (addr or value).strip().lower()
