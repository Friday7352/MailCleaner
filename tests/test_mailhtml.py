from mailcleaner import mailhtml

HOSTILE = """<html><head><title>x</title><meta http-equiv="refresh" content="0;url=https://evil">
<script>alert(1)</script><link rel=stylesheet href=https://evil/css></head>
<body onload="steal()"><p style="color:red" onclick="x()">Hello <b>Friday</b> &amp; co</p>
<a href="javascript:alert(1)">bad</a> <a href="https://good.example/x?a=1&b=2" target="_self">good</a>
<iframe src="https://evil"></iframe><form action="https://evil"><input name=p><button>Go</button></form>
<img src="https://tracker.example/pixel.gif" onerror="x()"><img src="data:image/png;base64,AAAA">
<svg><script>alert(2)</script></svg><object data="x"></object><!-- comment --></body></html>"""


def test_sanitize_hostile_html():
    out = mailhtml.sanitize(HOSTILE)
    low = out.lower()
    for bad in ("<script", "alert(", "onload", "onclick", "onerror", "javascript:", "<iframe", "<form", "<input",
                "<button", "<meta", "<link", "<object", "<svg", "comment", "<title"):
        assert bad not in low, bad
    assert '<p style="color:red">Hello <b>Friday</b> &amp; co</p>' in out
    assert 'href="https://good.example/x?a=1&amp;b=2" rel="noopener noreferrer" target="_blank"' in out
    assert 'src="data:image/png;base64,AAAA"' in out


def test_images_blocked_unless_allowed():
    blocked = mailhtml.render(HOSTILE, None, images=False)
    assert "img-src data:;" in blocked["srcdoc"] and "default-src 'none'" in blocked["srcdoc"]
    assert blocked["remote_images"] is True
    allowed = mailhtml.render(HOSTILE, None, images=True)
    assert "img-src data: https: http:;" in allowed["srcdoc"]


def test_remote_image_detection():
    assert not mailhtml.render("<p>plain <img src='cid:logo'></p>", None)["remote_images"]
    assert mailhtml.render("<td style=\"background:url('https://x/y.png')\">", None)["remote_images"]
    assert mailhtml.render('<img src="//cdn.x/y.png">', None)["remote_images"]


def test_plain_text_escaped_and_linkified():
    doc = mailhtml.render(None, "Hi <there>\nPay at https://power.example/pay?x=1 thanks")["srcdoc"]
    assert "Hi &lt;there&gt;" in doc
    assert '<a href="https://power.example/pay?x=1" rel="noopener noreferrer" target="_blank">' in doc
    assert mailhtml.render(None, None)["srcdoc"].count("(This email has no text.)") == 1
