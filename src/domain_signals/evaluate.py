"""Scores agent verdicts against known labels.

Labels are "phishing" or "clean". A verdict of "suspicious" counts as flagging the
domain: for a fraud tool, sending a phishing domain to a human for review is a catch,
letting it through as "clean" is a miss.
"""

from collections import Counter
from typing import Any


def is_correct(label: str, verdict: str | None) -> bool:
    if verdict is None:
        return False
    flagged = verdict in ("phishing", "suspicious")
    return flagged if label == "phishing" else not flagged


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """`rows` holds one dict per domain with at least `label` and `verdict`."""
    counts = Counter((r["label"], r["verdict"]) for r in rows)
    phishing = [r for r in rows if r["label"] == "phishing"]
    clean = [r for r in rows if r["label"] == "clean"]
    correct = sum(is_correct(r["label"], r["verdict"]) for r in rows)
    return {
        "total": len(rows),
        "accuracy": round(correct / len(rows), 3) if rows else None,
        # Recall: of the phishing domains, how many were flagged?
        "phishing_caught": sum(is_correct("phishing", r["verdict"]) for r in phishing),
        "phishing_total": len(phishing),
        # False alarms: clean domains flagged as phishing or suspicious.
        "false_alarms": sum(not is_correct("clean", r["verdict"]) for r in clean),
        "clean_total": len(clean),
        "no_verdict": sum(r["verdict"] is None for r in rows),
        "matrix": {
            f"{label}->{verdict}": n for (label, verdict), n in sorted(counts.items(), key=str)
        },
    }
