from datetime import datetime, timezone

import requests

from mailcleaner.classifier import OllamaClassifier, html_to_text, parse_verdict
from mailcleaner.models import Message
from mailcleaner.precheck import hints


def msg(**kw):
    base = dict(id="m1", mailbox="gmail", sender="deals@shop.com", sender_name="Shop",
                subject="Huge sale", received_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
                body_text="Everything 50% off", headers={}, labels=[])
    base.update(kw)
    return Message(**base)


def test_parse_valid():
    v = parse_verdict('{"category": "ad", "confidence": 0.93, "reason": "sale promo"}')
    assert v.category == "ad" and v.confidence == 0.93 and v.reason == "sale promo"


def test_parse_rejects_unknown_category():
    assert parse_verdict('{"category": "spam", "confidence": 0.9, "reason": "x"}') is None


def test_parse_rejects_confidence_out_of_range():
    assert parse_verdict('{"category": "ad", "confidence": 1.7, "reason": "x"}') is None
    assert parse_verdict('{"category": "ad", "confidence": "high", "reason": "x"}') is None


def test_parse_rejects_garbage():
    assert parse_verdict("sure! it's an ad") is None
    assert parse_verdict("[]") is None


class FakeResp:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def test_classify_sends_schema_and_parses():
    captured = {}

    def post(url, json=None, timeout=None):
        captured.update(url=url, body=json)
        return FakeResp({"message": {"content": '{"category":"ad","confidence":0.9,"reason":"promo"}'}})

    c = OllamaClassifier("http://ollama:11434", "qwen2.5:7b", body_chars=10, post=post)
    v = c.classify(msg(body_text="x" * 500))
    assert v.category == "ad"
    assert captured["url"] == "http://ollama:11434/api/chat"
    assert captured["body"]["format"]["properties"]["category"]["enum"][0] == "ad"
    assert captured["body"]["options"]["temperature"] == 0
    user = captured["body"]["messages"][-1]["content"]
    assert "x" * 10 in user and "x" * 11 not in user


def test_classify_returns_none_on_http_error():
    def post(*a, **k):
        raise requests.ConnectionError("down")

    assert OllamaClassifier("http://o", "m", post=post).classify(msg()) is None


def test_hints_list_unsubscribe_and_promotions_label():
    h = hints(msg(headers={"list-unsubscribe": "<mailto:x>", "precedence": "bulk"},
                  labels=["CATEGORY_PROMOTIONS"]))
    joined = " ".join(h)
    assert "List-Unsubscribe" in joined and "Promotions" in joined and "bulk" in joined


def test_html_to_text_strips_tags_and_scripts():
    out = html_to_text("<html><style>.a{}</style><script>alert(1)</script><p>Hello&nbsp;<b>you</b></p></html>")
    assert "Hello" in out and "you" in out
    assert "alert" not in out and ".a{" not in out


def test_cpu_mode_sends_num_gpu_zero_and_tags():
    sent = {}

    def post(url, json=None, timeout=None):
        sent["body"] = json
        return FakeResp({"message": {"content": '{"category":"personal","confidence":0.9,"reason":"x",'
                                                '"tags":["rental","made-up"]}'}})

    c = OllamaClassifier("http://o", "m", post=post, use_gpu=False)
    v = c.classify(msg(), {"rental": "about my rental property"})
    assert sent["body"]["options"]["num_gpu"] == 0
    assert sent["body"]["format"]["properties"]["tags"]["items"]["enum"] == ["rental"]
    assert "rental: about my rental property" in sent["body"]["messages"][0]["content"]
    assert v.tags == ["rental"]  # unknown tags dropped


def test_gpu_mode_has_no_num_gpu_and_unload():
    calls = []

    def post(url, json=None, timeout=None):
        calls.append((url, json))
        return FakeResp({"message": {"content": '{"category":"ad","confidence":0.9,"reason":"x"}'}})

    c = OllamaClassifier("http://o", "m", post=post)
    c.classify(msg())
    assert "num_gpu" not in calls[0][1]["options"]
    assert c.unload() and calls[-1] == ("http://o/api/generate", {"model": "m", "keep_alive": 0})


def test_answer_length_is_capped_so_odd_emails_cant_hang():
    sent = {}

    def post(url, json=None, timeout=None):
        sent.update(body=json, timeout=timeout)
        return FakeResp({"message": {"content": '{"category":"ad","confidence":0.9,"reason":"x"}'}})

    OllamaClassifier("http://o", "m", post=post).classify(msg())
    assert sent["body"]["options"]["num_predict"] == 200
    assert sent["body"]["format"]["properties"]["reason"]["maxLength"] == 120
    assert sent["timeout"] == 60
