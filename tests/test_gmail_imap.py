import imaplib
import re
from datetime import datetime, timezone

import pytest

from mailcleaner.engine import run_mailbox
from mailcleaner.models import Verdict
from mailcleaner.providers.gmail_imap import (GmailImapProvider, parse_labels, parse_list_line,
                                              parse_meta, quote)

from .conftest import ScriptedClassifier

RAW_AD = (b"From: \"Shop\" <deals@shop.com>\r\nSubject: =?utf-8?q?Huge_sale_=F0=9F=94=A5?=\r\n"
          b"List-Unsubscribe: <mailto:u@shop.com>\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
          b"<html><style>p{}</style><p>50% off&nbsp;everything</p></html>")
RAW_CODE = (b"From: Microsoft <account@microsoft.com>\r\nSubject: Your code\r\n"
            b"Content-Type: multipart/alternative; boundary=b\r\n\r\n--b\r\nContent-Type: text/plain\r\n\r\n"
            b"Code 482913\r\n--b\r\nContent-Type: text/html\r\n\r\n<p>Code 482913</p>\r\n--b--\r\n")


def test_parse_meta_real_gmail_line():
    line = (b'3 (X-GM-MSGID 1785412337811450887 X-GM-LABELS ("\\\\Important" "\\\\Inbox" "My Label" Quarantine) '
            b'UID 4521 INTERNALDATE "04-Dec-2026 21:15:02 -0600")')
    m = parse_meta(line)
    assert m["uid"] == "4521" and m["msgid"] == "1785412337811450887"
    assert m["labels"] == ["\\Important", "\\Inbox", "My Label", "Quarantine"]
    assert m["date"] == datetime(2026, 12, 5, 3, 15, 2, tzinfo=timezone.utc)


def test_parse_meta_empty_labels():
    assert parse_meta(b"1 (UID 9 X-GM-MSGID 77 X-GM-LABELS ())")["labels"] == []


def test_parse_labels_bare_and_quoted():
    assert parse_labels(r'\Inbox "a \"b\"" plain') == ["\\Inbox", 'a "b"', "plain"]


def test_parse_list_line_special_use():
    assert parse_list_line(b'(\\HasNoChildren \\Trash) "/" "[Google Mail]/Bin"') == (
        {"\\hasnochildren", "\\trash"}, "[Google Mail]/Bin")
    assert parse_list_line(b'(\\HasNoChildren) "/" INBOX') == ({"\\hasnochildren"}, "INBOX")


def test_quote():
    assert quote('[Gmail]/All Mail') == '"[Gmail]/All Mail"'
    assert quote('a"b') == '"a\\"b"'


class FakeGmail:
    """Just enough of Gmail's IMAP server. uid == X-GM-MSGID for simplicity."""

    def __init__(self):
        self.msgs = {}  # msgid -> dict(labels=set, raw=bytes, trash=bool, promo=bool)
        self.selected = None
        self.readonly = True
        self.created = []
        self.logins = 0
        self.fail_next = False
        self.peeked = []

    def add(self, msgid, raw, labels=("\\Inbox",), promo=False):
        self.msgs[msgid] = dict(labels=set(labels), raw=raw, trash=False, promo=promo, flags=set())

    # connection factory
    def __call__(self):
        return self

    def login(self, user, pw):
        if pw != "abcdabcdabcdabcd":
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")
        self.logins += 1
        return "OK", [b"ok"]

    def logout(self):
        return "BYE", []

    def status(self, name, items):
        self.selected = name.strip('"')
        vis = self._visible()
        unseen = sum(1 for m in vis if "\\Seen" not in self.msgs[m]["flags"])
        return "OK", [f'{name} (MESSAGES {len(vis)} UNSEEN {unseen})'.encode()]

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\Noselect \\HasChildren) "/" "[Gmail]"',
                      b'(\\HasNoChildren) "/" "Bills"', b'(\\All \\HasNoChildren) "/" "[Gmail]/All Mail"',
                      b'(\\HasNoChildren \\Trash) "/" "[Gmail]/Trash"', b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"',
                      b'(\\HasNoChildren) "/" "Quarantine"']

    def create(self, name):
        self.created.append(name)
        return "NO", [b"[ALREADYEXISTS] Duplicate folder name Quarantine"]

    def _visible(self):
        f = self.selected
        out = []
        for mid, m in self.msgs.items():
            if f == "[Gmail]/Trash":
                ok = m["trash"]
            elif m["trash"]:
                ok = False
            elif f == "INBOX":
                ok = "\\Inbox" in m["labels"]
            elif f == "[Gmail]/All Mail":
                ok = True
            elif f == "[Gmail]/Sent Mail":
                ok = "\\Sent" in m["labels"]
            else:
                ok = f in m["labels"]
            if ok:
                out.append(mid)
        return out

    def select(self, mailbox, readonly=True):
        if self.fail_next:
            self.fail_next = False
            raise imaplib.IMAP4.abort("socket closed")
        self.selected = mailbox.strip('"')
        self.readonly = readonly
        return "OK", [str(len(self._visible())).encode()]

    def uid(self, cmd, *args):
        vis = self._visible()
        if cmd == "SEARCH":
            if args[0] == "X-GM-MSGID":
                hit = [args[1]] if args[1] in vis else []
            elif args[0] == "X-GM-RAW":
                hit = [m for m in vis if self.msgs[m]["promo"]]
            else:
                hit = vis
            return "OK", [" ".join(hit).encode()]
        if cmd == "FETCH":
            uids = [u for u in args[0].split(",") if u in vis]
            if "BODY.PEEK[]" in args[1] and self.fail_next:  # unused hook
                pass
            if "BODY.PEEK[]" in args[1]:
                self.peeked += uids
                return "OK", [(f"1 (UID {u} BODY[]<0> {{9}}".encode(), self.msgs[u]["raw"]) for u in uids] + [b")"]
            if "HEADER.FIELDS (FROM SUBJECT DATE)" in args[1]:
                out = []
                for u in uids:
                    m = self.msgs[u]
                    labs = " ".join('"' + l.replace("\\", "\\\\") + '"' for l in sorted(m["labels"]))
                    fl = " ".join(sorted(m["flags"]))
                    att = ' BODYSTRUCTURE (("text" "plain") ("application" "pdf" NIL NIL NIL "base64" 9 NIL ("attachment" ("filename" "a.pdf"))) "mixed")' if m.get("att") else ' BODYSTRUCTURE ("text" "plain")'
                    meta = f'1 (UID {u} X-GM-MSGID {u} FLAGS ({fl}) X-GM-LABELS ({labs}) INTERNALDATE "0{u[-1]}-Dec-2026 10:00:00 +0000"{att} BODY[HEADER.FIELDS (FROM SUBJECT DATE)] {{9}}'
                    hdr = m["raw"].split(b"\r\n\r\n")[0] + b"\r\n\r\n"
                    out += [(meta.encode(), hdr), b")"]
                return "OK", out
            if args[1] == "(UID FLAGS)":
                return "OK", [(f"1 (UID {u} FLAGS ({' '.join(sorted(self.msgs[u]['flags']))})".encode(), b"")
                              for u in uids]
            if "HEADER.FIELDS" in args[1]:
                return "OK", [(f"1 (UID {u} BODY[HEADER.FIELDS (TO CC)] {{9}}".encode(), self.msgs[u]["raw"]) for u in uids]
            lines = []
            for u in uids:
                labs = " ".join('"' + l.replace("\\", "\\\\") + '"' for l in sorted(self.msgs[u]["labels"]))
                lines.append(f'1 (UID {u} X-GM-MSGID {u} X-GM-LABELS ({labs}) '
                             f'INTERNALDATE "05-Dec-2026 10:00:00 +0000")'.encode())
            return "OK", lines
        if cmd == "STORE":
            assert not self.readonly, "STORE needs a read-write SELECT"
            uid, op, labels = args
            if "FLAGS" in op and "X-GM" not in op:
                found = set(re.findall(r"\\\w+", labels))
                if op.startswith("-"):
                    self.msgs[uid]["flags"] -= found
                else:
                    self.msgs[uid]["flags"] |= found
                return "OK", []
            names = [n.strip('"') for n in re.findall(r'"[^"]*"|\\\w+', labels)]
            for n in names:
                (self.msgs[uid]["labels"].add if op.startswith("+") else self.msgs[uid]["labels"].discard)(n)
            return "OK", []
        if cmd == "MOVE":
            dest = args[1].strip('"')
            if dest == "[Gmail]/Trash":
                self.msgs[args[0]]["trash"] = True
            else:
                self.msgs[args[0]]["trash"] = False
                self.msgs[args[0]]["labels"] = {"\\Inbox"} if dest == "INBOX" else {dest}
            return "OK", []
        raise AssertionError(cmd)


@pytest.fixture
def gm():
    g = FakeGmail()
    g.add("101", RAW_AD, promo=True)
    g.add("102", RAW_CODE)
    g.add("201", b"To: Mom <MOM@family.net>, x@y.com\r\nCc: boss@work.com\r\n\r\n", labels=("\\Sent",))
    return g


def provider(g):
    return GmailImapProvider("gmail", "me@gmail.com", "abcd abcd abcd abcd", connect=g)


def test_bad_password_message():
    with pytest.raises(RuntimeError, match="app password"):
        GmailImapProvider("gmail", "me@gmail.com", "wrong", connect=FakeGmail()).folders()


def test_list_inbox_parses_and_peeks(gm):
    p = provider(gm)
    msgs = {m.id: m for m in p.list_inbox(datetime(2026, 12, 1, tzinfo=timezone.utc))}
    assert set(msgs) == {"101", "102"}
    ad = msgs["101"]
    assert ad.sender == "deals@shop.com" and ad.subject == "Huge sale 🔥"
    assert "50% off everything" in ad.body_text and "p{}" not in ad.body_text
    assert "CATEGORY_PROMOTIONS" in ad.labels and "List-Unsubscribe" in ad.headers
    assert msgs["102"].body_text == "Code 482913"


def test_skip_avoids_downloading(gm):
    p = provider(gm)
    list(p.list_inbox(datetime(2026, 12, 1, tzinfo=timezone.utc), skip=lambda mid: mid == "101"))
    assert gm.peeked == ["102"]


def test_quarantine_restore_trash_and_location(gm):
    p = provider(gm)
    p.quarantine("101")
    assert gm.msgs["101"]["labels"] == {"Quarantine"}
    assert p.location("101") == "quarantine" and p.quarantine_ids() == {"101"}
    p.restore("101")
    assert gm.msgs["101"]["labels"] == {"\\Inbox"}
    assert p.location("101") == "inbox" and p.quarantine_ids() == set()
    p.quarantine("101")
    p.trash("101")
    assert gm.msgs["101"]["trash"] and p.location("101") == "other"
    assert p.location("999") is None


def test_sent_recipients(gm):
    assert provider(gm).sent_recipients() == {"mom@family.net", "x@y.com", "boss@work.com"}


def test_reconnects_after_dropped_connection(gm):
    p = provider(gm)
    p.folders()
    gm.fail_next = True
    assert p.location("102") == "inbox"
    assert gm.logins == 2


def test_engine_end_to_end_with_imap(gm, db, cfg):
    p = provider(gm)
    clf = ScriptedClassifier({"102": Verdict("code", 0.99, "otp")})
    run_mailbox(p, db, clf, cfg.mailboxes[0], cfg)
    assert "\\Inbox" not in gm.msgs["101"]["labels"] and "Quarantine" in gm.msgs["101"]["labels"]
    assert "\\Inbox" in gm.msgs["102"]["labels"]
    assert db.is_contact("gmail", "mom@family.net")


def test_imap_mark_read_star_move(gm):
    p = provider(gm)
    assert p.is_read("102") is False
    p.mark_read("102")
    p.star("102")
    assert p.is_read("102") is True and "\\Flagged" in gm.msgs["102"]["flags"]
    p.move_to_folder("102", "Bills")
    assert gm.msgs["102"]["labels"] == {"Bills"}
    assert '"Bills"' in gm.created
    assert p.location("102") == "other" and p.is_read("999") is None


RAW_ATTACH = (b"From: Power Co <bill@power.com>\r\nSubject: Your bill\r\nTo: me@gmail.com\r\n"
              b"Content-Type: multipart/mixed; boundary=x\r\n\r\n--x\r\nContent-Type: text/html\r\n\r\n"
              b"<p>Amount due <b>$80</b></p>\r\n--x\r\nContent-Type: application/pdf\r\n"
              b"Content-Disposition: attachment; filename=bill.pdf\r\nContent-Transfer-Encoding: base64\r\n\r\n"
              b"JVBERi0xLjQK\r\n--x--\r\n")


def test_imap_folders_skip_noselect_and_empty_folder(gm):
    p = provider(gm)
    folders = p.list_folders()
    names = [f["id"] for f in folders]
    assert "[Gmail]" not in names and names[0] == "INBOX"
    inbox = folders[0]
    assert inbox["role"] == "inbox" and inbox["total"] == 2 and inbox["unread"] == 2
    roles = {f["id"]: f["role"] for f in folders}
    assert roles["Quarantine"] == "quarantine" and roles["[Gmail]/Trash"] == "trash" and roles["Bills"] == "custom"
    assert next(f["name"] for f in folders if f["id"] == "[Gmail]/All Mail") == "All Mail"
    assert p.list_messages("Bills") == {"messages": [], "has_more": False}


def test_imap_list_messages_newest_first_and_search(gm):
    p = provider(gm)
    gm.msgs["102"]["flags"].add("\\Seen")
    res = p.list_messages("INBOX", limit=1)
    assert res["has_more"] is True and res["messages"][0]["id"] == "102"
    m = p.list_messages("INBOX")["messages"]
    assert [x["id"] for x in m] == ["102", "101"]
    assert m[1]["sender"] == "deals@shop.com" and m[1]["unread"] is True and m[0]["unread"] is False
    assert m[1]["subject"] == "Huge sale 🔥"
    assert [x["id"] for x in p.list_messages("INBOX", search="anything")["messages"]] == ["101"]  # fake: promos


def test_imap_get_message_html_and_attachments(gm):
    gm.add("103", RAW_ATTACH)
    msg = provider(gm).get_message("103")
    assert "Amount due" in msg["html"] and msg["attachments"][0]["name"] == "bill.pdf"
    assert msg["sender"] == "bill@power.com" and msg["web_url"].endswith(f"{103:x}")
    with pytest.raises(LookupError):
        provider(gm).get_message("999")


def test_imap_move_from_quarantine_updates_labels(gm):
    p = provider(gm)
    p.quarantine("101")
    p.move_message("101", "Quarantine", "Bills")
    assert gm.msgs["101"]["labels"] == {"Bills"}
    p.move_message("101", "Bills", "INBOX")
    assert gm.msgs["101"]["labels"] == {"\\Inbox"}
    p.move_message("101", "INBOX", "[Gmail]/Trash")
    assert gm.msgs["101"]["trash"]
    p.move_message("101", "[Gmail]/Trash", "INBOX")
    assert not gm.msgs["101"]["trash"] and gm.msgs["101"]["labels"] == {"\\Inbox"}
    p.mark_read("101"); p.mark_unread("101")
    assert p.is_read("101") is False
