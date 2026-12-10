"""Cheap header signals passed to the model as hints (never decisions on their own)."""
from __future__ import annotations

from .models import Message, bare_address


def hints(msg: Message) -> list[str]:
    h = {k.lower(): v for k, v in msg.headers.items()}
    out: list[str] = []
    if "list-unsubscribe" in h:
        out.append("Has a List-Unsubscribe header (bulk/mailing-list sender).")
    prec = h.get("precedence", "").lower()
    if prec in ("bulk", "list", "junk"):
        out.append(f"Precedence header is '{prec}'.")
    if "x-campaign" in h or "x-mailchimp-campaign" in h or "x-campaignid" in h:
        out.append("Has marketing campaign headers.")
    labels = {l.upper() for l in msg.labels}
    if "CATEGORY_PROMOTIONS" in labels:
        out.append("Gmail put this in the Promotions tab.")
    if "OUTLOOK_OTHER" in labels:
        out.append("Outlook sorted this into the 'Other' tab (not Focused).")
    if "SPAM" in labels:
        out.append("Gmail flagged this as spam.")
    local = bare_address(msg.sender).split("@")[0]
    if any(t in local for t in ("noreply", "no-reply", "donotreply")):
        out.append("Sent from a no-reply address (automated; could be a notification OR marketing).")
    return out
