"""Exercise the real connectors against simulated Gmail / Graph APIs."""
import json
from datetime import datetime, timezone

from mailcleaner.providers.gmail import GmailProvider
from mailcleaner.providers.outlook import OutlookProvider

from .test_providers import b64, gmail_raw


class Exec:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


class FakeGmailUsers:
    def __init__(self):
        self.labels_store = [{"id": "Label_1", "name": "Other"}]
        self.msgs = {"g1": {"labels": ["INBOX"]}}
        self.list_calls = []
        self.modified = []

    # users().labels()
    def labels(self):
        outer = self

        class L:
            def list(self, userId):
                return Exec({"labels": outer.labels_store})

            def create(self, userId, body):
                lab = {"id": "Label_Q", "name": body["name"]}
                outer.labels_store.append(lab)
                return Exec(lab)
        return L()

    def messages(self):
        outer = self

        class M:
            def list(self, userId, maxResults, pageToken=None, **kw):
                outer.list_calls.append(kw)
                return Exec({"messages": [{"id": "g1"}]})

            def get(self, userId, id, format, **kw):
                if format == "full":
                    raw = gmail_raw([{"mimeType": "text/plain", "body": {"data": b64("hi")}}])
                    return Exec(raw)
                if format == "metadata":
                    return Exec({"payload": {"headers": [{"name": "To", "value": "A <a@x.com>, b@y.com"}]}})
                return Exec({"labelIds": outer.msgs[id]["labels"]})

            def modify(self, userId, id, body):
                outer.modified.append((id, body))
                return Exec({})

            def trash(self, userId, id):
                outer.modified.append((id, "TRASH"))
                return Exec({})
        return M()


class FakeService:
    def __init__(self):
        self.u = FakeGmailUsers()

    def users(self):
        return self.u


def test_gmail_provider_flow():
    svc = FakeService()
    p = GmailProvider("gmail", None, "Quarantine", service=svc)
    since = datetime(2026, 12, 1, tzinfo=timezone.utc)
    msgs = list(p.list_inbox(since))
    assert msgs[0].body_text == "hi"
    assert svc.u.list_calls[0]["q"] == f"in:inbox after:{int(since.timestamp())}"
    assert list(p.list_inbox(since, skip=lambda mid: True)) == []
    p.quarantine("g1")
    assert svc.u.modified[-1] == ("g1", {"addLabelIds": ["Label_Q"], "removeLabelIds": ["INBOX"]})
    assert any(l["name"] == "Quarantine" for l in svc.u.labels_store)
    p.restore("g1")
    assert svc.u.modified[-1] == ("g1", {"addLabelIds": ["INBOX"], "removeLabelIds": ["Label_Q"]})
    p.quarantine_ids()
    assert svc.u.list_calls[-1] == {"labelIds": ["Label_Q"], "q": "-in:inbox"}
    assert p.location("g1") == "inbox"
    svc.u.msgs["g1"]["labels"] = ["Label_Q"]
    assert p.location("g1") == "quarantine"
    assert p.sent_recipients(limit=1) == {"a@x.com", "b@y.com"}


class FakeAuth:
    def token(self):
        return "tok"


class FakeResp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code = status
        self.payload = payload or {}
        self.headers = headers or {}
        self.content = json.dumps(self.payload).encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self):
        self.calls = []
        self.throttle_once = True

    def request(self, method, url, headers=None, timeout=None, params=None, json=None):
        self.calls.append((method, url, params, json, headers))
        path = url.replace("https://graph.microsoft.com/v1.0", "")
        if path == "/me/mailFolders" and method == "GET":
            return FakeResp(200, {"value": []})
        if path == "/me/mailFolders" and method == "POST":
            return FakeResp(201, {"id": "QF"})
        if path == "/me/mailFolders/inbox":
            return FakeResp(200, {"id": "INBOXID"})
        if path == "/me/mailFolders/inbox/messages":
            if self.throttle_once:
                self.throttle_once = False
                return FakeResp(429, headers={"Retry-After": "0"})
            return FakeResp(200, {"value": [{"id": "o1", "subject": "Sale", "receivedDateTime": "2026-12-01T00:00:00Z",
                                             "from": {"emailAddress": {"address": "x@shop.com", "name": "Shop"}},
                                             "body": {"contentType": "text", "content": "buy"}}],
                                  "@odata.nextLink": None})
        if path.endswith("/move"):
            return FakeResp(201, {"id": "o1"})
        if path == "/me/messages/o1":
            return FakeResp(200, {"parentFolderId": "INBOXID"})
        if path == "/me/messages/gone":
            return FakeResp(404)
        if path == "/me/mailFolders/QF/messages":
            return FakeResp(200, {"value": [{"id": "o2"}]})
        return FakeResp(404)


def test_outlook_provider_flow():
    s = FakeSession()
    p = OutlookProvider("hotmail", "cid", None, auth=FakeAuth(), session=s)
    msgs = list(p.list_inbox(datetime(2026, 12, 1, tzinfo=timezone.utc)))
    assert msgs[0].sender == "x@shop.com"
    list_call = [c for c in s.calls if c[1].endswith("/inbox/messages")][-1]
    assert list_call[2]["$filter"] == "receivedDateTime ge 2026-12-01T00:00:00Z"
    assert 'IdType="ImmutableId"' in list_call[4]["Prefer"]
    p.quarantine("o1")
    move = [c for c in s.calls if c[1].endswith("/move")][-1]
    assert move[3] == {"destinationId": "QF"}
    p.trash("o1")
    assert [c for c in s.calls if c[1].endswith("/move")][-1][3] == {"destinationId": "deleteditems"}
    assert p.location("o1") == "inbox"
    assert p.location("gone") is None
    assert p.quarantine_ids() == {"o2"}


class HeaderRejectingSession(FakeSession):
    def request(self, method, url, headers=None, timeout=None, params=None, json=None):
        if url.endswith("/inbox/messages") and params and "internetMessageHeaders" in params.get("$select", ""):
            self.calls.append((method, url, params, json, headers))
            return FakeResp(400, {"error": {"code": "ErrorInvalidProperty"}})
        return super().request(method, url, headers, timeout, params, json)


def test_outlook_falls_back_when_headers_rejected():
    s = HeaderRejectingSession()
    s.throttle_once = False
    p = OutlookProvider("hotmail", "cid", None, auth=FakeAuth(), session=s)
    msgs = list(p.list_inbox(datetime(2026, 12, 1, tzinfo=timezone.utc)))
    assert [m.id for m in msgs] == ["o1"]
    assert p._with_headers is False
    list(p.list_inbox(datetime(2026, 12, 1, tzinfo=timezone.utc)))
    rejected = [c for c in s.calls if c[2] and "internetMessageHeaders" in c[2].get("$select", "")]
    assert len(rejected) == 1  # only probed once


class ViewerSession(FakeSession):
    def __init__(self):
        super().__init__()
        self.throttle_once = False

    def request(self, method, url, headers=None, timeout=None, params=None, json=None):
        path = url.replace("https://graph.microsoft.com/v1.0", "")
        wk = {"/me/mailFolders/inbox": "INBOXID", "/me/mailFolders/deleteditems": "DEL",
              "/me/mailFolders/sentitems": "SENT", "/me/mailFolders/junkemail": "JUNK", "/me/mailFolders/drafts": "DR"}
        if path in wk:
            self.calls.append((method, url, params, json, headers))
            return FakeResp(200, {"id": wk[path]})
        if path == "/me/mailFolders/archive":
            return FakeResp(404)
        if path == "/me/mailFolders" and method == "GET" and params and "$select" in params:
            return FakeResp(200, {"value": [
                {"id": "DEL", "displayName": "Deleted Items", "unreadItemCount": 0, "totalItemCount": 9, "childFolderCount": 0},
                {"id": "INBOXID", "displayName": "Inbox", "unreadItemCount": 3, "totalItemCount": 40, "childFolderCount": 1},
                {"id": "QF", "displayName": "Quarantine", "unreadItemCount": 2, "totalItemCount": 2, "childFolderCount": 0}]})
        if path == "/me/mailFolders/INBOXID/childFolders":
            return FakeResp(200, {"value": [{"id": "RENT", "displayName": "Rental", "unreadItemCount": 1,
                                             "totalItemCount": 4, "childFolderCount": 0}]})
        if path == "/me/mailFolders/INBOXID/messages":
            self.calls.append((method, url, params, json, headers))
            return FakeResp(200, {"value": [{"id": "m1", "subject": "Hi", "receivedDateTime": "2026-12-05T10:00:00Z",
                                             "from": {"emailAddress": {"name": "Sam", "address": "Sam@X.com"}},
                                             "isRead": False, "flag": {"flagStatus": "flagged"}, "hasAttachments": True,
                                             "bodyPreview": "are we still on"}], "@odata.nextLink": "next"})
        if path == "/me/messages/m1" and method == "GET":
            self.calls.append((method, url, params, json, headers))
            return FakeResp(200, {"id": "m1", "subject": "Hi", "body": {"contentType": "html", "content": "<p>hey</p>"},
                                  "from": {"emailAddress": {"name": "Sam", "address": "sam@x.com"}},
                                  "toRecipients": [{"emailAddress": {"address": "me@hotmail.com"}}],
                                  "isRead": True, "webLink": "https://outlook.live.com/m1", "hasAttachments": True})
        if path == "/me/messages/m1/attachments":
            return FakeResp(200, {"value": [{"name": "lease.pdf", "size": 1200, "contentType": "application/pdf", "isInline": False},
                                            {"name": "logo.png", "size": 10, "contentType": "image/png", "isInline": True}]})
        if path == "/me/messages/gone":
            return FakeResp(404)
        return super().request(method, url, headers, timeout, params, json)


def test_outlook_folders_and_messages():
    s = ViewerSession()
    p = OutlookProvider("hotmail", "cid", None, auth=FakeAuth(), session=s)
    folders = p.list_folders()
    assert [(f["name"], f["role"]) for f in folders] == [("Inbox", "inbox"), ("Quarantine", "quarantine"),
                                                         ("Deleted Items", "trash"), ("Inbox/Rental", "custom")]
    res = p.list_messages("INBOXID")
    m = res["messages"][0]
    assert res["has_more"] and m["sender"] == "sam@x.com" and m["unread"] and m["starred"] and m["has_attachments"]
    assert m["preview"] == "are we still on"
    call = [c for c in s.calls if c[1].endswith("/INBOXID/messages")][-1]
    assert call[2]["$orderby"] == "receivedDateTime desc"
    p.list_messages("INBOXID", search='lease "pdf"')
    call = [c for c in s.calls if c[1].endswith("/INBOXID/messages")][-1]
    assert call[2]["$search"] == '"lease pdf"' and "$orderby" not in call[2]


def test_outlook_get_message_prefers_html():
    s = ViewerSession()
    p = OutlookProvider("hotmail", "cid", None, auth=FakeAuth(), session=s)
    msg = p.get_message("m1")
    assert msg["html"] == "<p>hey</p>" and msg["text"] is None and msg["to"] == "me@hotmail.com"
    assert [a["name"] for a in msg["attachments"]] == ["lease.pdf"]
    get = [c for c in s.calls if c[1].endswith("/me/messages/m1")][-1]
    assert 'body-content-type="html"' in get[4]["Prefer"]
    import pytest
    with pytest.raises(LookupError):
        p.get_message("gone")
