"""Ollama-backed email classifier. Any failure returns None, which means 'leave it alone'."""
from __future__ import annotations

import json
import logging
import re
from html.parser import HTMLParser

import requests

from .models import CATEGORIES, Message, Verdict, bare_address
from .precheck import hints

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You sort email for one person. Pick the category that best describes each email.

Categories (pick exactly one):
- ad: advertising or marketing. Sales, discounts, coupons, product launches, "we miss you",
  newsletters that mainly promote products, cold sales pitches, sponsored content, spam offers.
- code: one-time passcodes, verification codes, login links, email confirmations.
- receipt: order confirmations, receipts, invoices for something already bought.
- shipping: shipping, delivery, tracking, pickup updates.
- bill: bills, statements, payment due or payment received notices.
- security: password resets, new sign-in alerts, account security notices.
- personal: written by a real person to this person (friends, family, work, landlord, tenants).
- other: anything useful that is not an ad and fits nothing above (account notices,
  appointment reminders, policy changes, school, government, etc.).

Rules:
- A receipt, shipping update, code, bill or security notice is NOT an ad even if it also
  contains a promo banner. Classify by the email's main purpose.
- Only choose "ad" when the main purpose is to sell or promote.
- confidence is 0.0 to 1.0: how sure you are of the category. If unsure, use a lower number.
- reason: under 15 words.
Reply with JSON only: {"category": "...", "confidence": 0.0, "reason": "...", "tags": []}"""

TAGS_PROMPT = """

Tags: also list, in "tags", the name of every one of these that clearly applies (or none):
{lines}"""


def build_schema(tag_names: list[str] | None = None) -> dict:
    props = {
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "confidence": {"type": "number"},
        "reason": {"type": "string", "maxLength": 120},  # forces the answer to close; see options()
    }
    required = ["category", "confidence", "reason"]
    if tag_names:
        props["tags"] = {"type": "array", "items": {"type": "string", "enum": list(tag_names)}}
        required.append("tags")
    return {"type": "object", "properties": props, "required": required}


SCHEMA = build_schema()


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self._skip += 1
        elif tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _TextExtractor()
    try:
        p.feed(html)
        p.close()
    except Exception:  # malformed HTML: fall back to crude tag strip
        return re.sub(r"<[^>]+>", " ", html)
    text = "".join(p.parts).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def parse_verdict(text: str, allowed_tags=None) -> Verdict | None:
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    cat = str(data.get("category", "")).strip().lower()
    conf = data.get("confidence")
    if cat not in CATEGORIES or isinstance(conf, bool) or not isinstance(conf, (int, float)):
        return None
    if not 0.0 <= float(conf) <= 1.0:
        return None
    raw_tags = data.get("tags") or []
    allowed = set(allowed_tags or [])
    tags = [t for t in raw_tags if isinstance(t, str) and t in allowed] if isinstance(raw_tags, list) else []
    return Verdict(cat, float(conf), str(data.get("reason", ""))[:200], list(dict.fromkeys(tags)))


class OllamaClassifier:
    def __init__(self, url: str, model: str, body_chars: int = 2000, post=requests.post, timeout: int = 60,
                 use_gpu: bool = True, get=requests.get):
        self.url = url.rstrip("/")
        self.model = model
        self.body_chars = body_chars
        self._post = post
        self._get = get
        self.timeout = timeout
        self.use_gpu = use_gpu  # False: tell Ollama to run on the CPU only (num_gpu=0)

    def build_user_prompt(self, msg: Message) -> str:
        body = (msg.body_text or "").strip()[: self.body_chars]
        hint_lines = "\n".join(f"- {h}" for h in hints(msg)) or "- none"
        return (f"From: {msg.sender_name} <{bare_address(msg.sender)}>\n"
                f"Subject: {msg.subject}\n"
                f"Signals:\n{hint_lines}\n"
                f"Body (trimmed):\n{body}")

    def options(self) -> dict:
        # num_predict caps the reply. A JSON verdict is ~40 tokens; without a cap a small model can get stuck
        # repeating itself inside "reason" on odd emails and run until the request times out.
        opts = {"temperature": 0, "num_predict": 200}
        if not self.use_gpu:
            opts["num_gpu"] = 0
        return opts

    def classify(self, msg: Message, custom_types: dict[str, str] | None = None) -> Verdict | None:
        names = list(custom_types or {})
        system = SYSTEM_PROMPT
        if names:
            system += TAGS_PROMPT.format(lines="\n".join(f"- {n}: {d}" for n, d in custom_types.items()))
        payload = {
            "model": self.model,
            "stream": False,
            "format": build_schema(names),
            "options": self.options(),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": self.build_user_prompt(msg)},
            ],
        }
        try:
            resp = self._post(f"{self.url}/api/chat", json=payload, timeout=self.timeout)
            resp.raise_for_status()
            content = resp.json()["message"]["content"]
        except Exception as e:  # network, HTTP, shape errors: no action
            log.warning("Ollama call failed for %s (%r): %s", msg.id, (msg.subject or "")[:60], e)
            return None
        verdict = parse_verdict(content, names)
        if verdict is None:
            log.warning("Unusable model reply for %s (%r): %r", msg.id, (msg.subject or "")[:60], content[:200])
        return verdict

    def unload(self) -> bool:
        """Free the GPU/RAM the model is using right now. It reloads on the next email."""
        try:
            resp = self._post(f"{self.url}/api/generate", json={"model": self.model, "keep_alive": 0}, timeout=30)
            resp.raise_for_status()
            return True
        except Exception as e:
            log.warning("Could not unload model: %s", e)
            return False

    def list_models(self) -> list[str]:
        try:
            resp = self._get(f"{self.url}/api/tags", timeout=5)
            resp.raise_for_status()
            return sorted(m["name"] for m in resp.json().get("models", []))
        except Exception:
            return []

    def reachable(self) -> bool:
        try:
            return self._get(f"{self.url}/api/tags", timeout=3).ok
        except Exception:
            return False
