"""Command line entry point.

domain-signals                 starts the HTTP API
domain-signals paypal.com      runs the phishing agent on one domain and prints its verdict
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path


def load_env_file(path: Path = Path(".env")) -> None:
    """Reads KEY=VALUE lines from .env, so the agent works without `--env-file`.
    Variables already set in the environment win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def main() -> None:
    if len(sys.argv) < 2:
        from domain_signals.app import run

        run()
        return

    # Before importing the agent: engines.py reads GEMINI_MODEL at import time.
    load_env_file()
    from domain_signals.agent import assess_domain
    from domain_signals.domain import InvalidDomainError, normalize_domain

    try:
        domain = normalize_domain(sys.argv[1])
    except InvalidDomainError as exc:
        sys.exit(f"Invalid domain: {exc}")

    trace_path = Path("traces") / f"cli-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    result = asyncio.run(assess_domain(domain, trace_path=trace_path))
    print(json.dumps(result, indent=2))
    print(f"\nTrace: {trace_path}")
