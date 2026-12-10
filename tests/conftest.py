from datetime import datetime, timedelta, timezone

import pytest

from mailcleaner.config import Config, MailboxConfig
from mailcleaner.db import Database
from mailcleaner.models import Message, Verdict


def make_msg(mid, sender="deals@shop.com", subject="Sale", hours_ago=1, body="50% off everything"):
    return Message(id=mid, mailbox="gmail", sender=sender, sender_name="", subject=subject,
                   received_at=datetime.now(timezone.utc) - timedelta(hours=hours_ago),
                   body_text=body, headers={}, labels=[])


class ScriptedClassifier:
    """Returns verdicts keyed by message id; default is a confident ad."""

    def __init__(self, verdicts=None, default=Verdict("ad", 0.95, "promo")):
        self.verdicts = verdicts or {}
        self.default = default
        self.calls = []

    def classify(self, msg):
        self.calls.append(msg.id)
        return self.verdicts.get(msg.id, self.default)


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "t.db")
    d.init()
    return d


@pytest.fixture
def cfg(tmp_path):
    c = Config(data_dir=tmp_path)
    c.mailboxes = [MailboxConfig(name="gmail", kind="gmail", dry_run=False)]
    return c
