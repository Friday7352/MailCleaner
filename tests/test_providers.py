import base64

from mailcleaner.precheck import hints
from mailcleaner.providers import gmail, outlook


def b64(s):
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def gmail_raw(parts):
    return {"id": "g1", "internalDate": "1764590400000", "labelIds": ["INBOX", "CATEGORY_PROMOTIONS"],
            "payload": {"mimeType": "multipart/alternative",
                        "headers": [{"name": "From", "value": '"Big Store" <News@BigStore.com>'},
                                    {"name": "Subject", "value": "Holiday deals"},
                                    {"name": "List-Unsubscribe", "value": "<mailto:u@bigstore.com>"}],
                        "parts": parts}}


def test_gmail_parse_message_prefers_plain_text():
    m = gmail.parse_message(gmail_raw([
        {"mimeType": "text/plain", "body": {"data": b64("Plain deals")}},
        {"mimeType": "text/html", "body": {"data": b64("<p>HTML deals</p>")}},
    ]), "gmail")
    assert m.body_text == "Plain deals"
    assert m.sender == "News@BigStore.com" and m.sender_name == "Big Store"
    assert m.subject == "Holiday deals" and m.received_at.year == 2025
    assert "Promotions" in " ".join(hints(m))


def test_gmail_parse_html_only():
    m = gmail.parse_message(gmail_raw([
        {"mimeType": "multipart/related", "parts": [
            {"mimeType": "text/html", "body": {"data": b64("<style>x{}</style><p>Only &amp; HTML</p>")}}]}
    ]), "gmail")
    assert m.body_text == "Only & HTML"


def test_outlook_parse_message():
    m = outlook.parse_message({
        "id": "AAk=", "subject": "Your code is 123456",
        "from": {"emailAddress": {"name": "Microsoft", "address": "account@microsoft.com"}},
        "receivedDateTime": "2026-12-01T10:00:00Z",
        "body": {"contentType": "text", "content": "  Use 123456  "},
        "internetMessageHeaders": [{"name": "List-Unsubscribe", "value": "<x>"}],
        "inferenceClassification": "other",
    }, "hotmail")
    assert m.body_text == "Use 123456" and m.sender == "account@microsoft.com"
    assert m.received_at.tzinfo is not None
    assert "OUTLOOK_OTHER" in m.labels and m.headers["List-Unsubscribe"] == "<x>"


def test_outlook_quotes_ids_in_urls():
    assert outlook.OutlookProvider._mid("AA/b+c=") == "AA%2Fb%2Bc%3D"
