from domain_signals.evaluate import is_correct, score


def test_suspicious_counts_as_flagged():
    assert is_correct("phishing", "suspicious") is True
    assert is_correct("clean", "suspicious") is False


def test_no_verdict_is_always_wrong():
    assert is_correct("phishing", None) is False
    assert is_correct("clean", None) is False


def test_score():
    rows = [
        {"label": "phishing", "verdict": "phishing"},
        {"label": "phishing", "verdict": "clean"},
        {"label": "clean", "verdict": "clean"},
        {"label": "clean", "verdict": "suspicious"},
        {"label": "clean", "verdict": None},
    ]
    result = score(rows)

    assert result["accuracy"] == 0.4
    assert (result["phishing_caught"], result["phishing_total"]) == (1, 2)
    assert (result["false_alarms"], result["clean_total"]) == (2, 3)
    assert result["no_verdict"] == 1
