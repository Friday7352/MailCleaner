from mailcleaner import explain


def test_sentence_examples():
    assert explain.sentence("quarantined", "ad", 0.97, "Ads go to Quarantine") == \
        "Looks like an ad (very sure, 97%). Moved to Quarantine by your “Ads go to Quarantine” filter."
    assert explain.sentence("waiting_read", "bill", 0.95, "Bills") == \
        "Looks like a bill (very sure, 95%). Waiting in your inbox: your “Bills” filter files it after you read it."
    assert explain.sentence("would_file", "bill", 0.8, "Bills", "Bills", dry=True) == \
        "Looks like a bill (fairly sure, 80%). Would move to Bills by your “Bills” filter. Dry run, so nothing was moved."
    assert explain.sentence("kept_allowlist", "ad", 0.99).endswith("on your allowlist, so it stays in your inbox.")
    assert explain.sentence("kept_contact", "personal", 0.9).endswith("emailed this sender before, so it stays in your inbox.")
    assert explain.sentence("kept", "ad", 0.6) == "Looks like an ad (unsure, 60%). Not sure enough to move it, so it stays in your inbox."
    assert "Matches your type “rental”" in explain.sentence("filed", "personal", 0.9, "Rental", "Rental", tags=["rental"])
    assert explain.sentence("error").startswith("The AI couldn't check")


def test_mailbox_summary():
    assert explain.mailbox_summary("gmail", {"seen": 0}) == "gmail: no new mail."
    assert explain.mailbox_summary("gmail", {"seen": 3, "quarantined": 1, "waiting": 1, "kept": 1}) == \
        "gmail: 3 new emails checked: 1 ad, 1 waiting until read, 1 kept."
