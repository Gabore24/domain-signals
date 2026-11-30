"""Runs the agent on labelled domains and prints how often it is right.

Usage (the key goes in .env, which git ignores):
    uv run --env-file .env python evals/run_eval.py --phishing 10 --clean 10
    uv run --env-file .env python evals/run_eval.py --no-blocklist
    uv run --env-file .env python evals/run_eval.py --provider claude   (paid)

Labels:
- clean: evals/clean_domains.txt (hand-picked, well-known sites).
- phishing: a random sample of the Phishing Army blocklist, taken at run time,
  because phishing domains die within days and a fixed list would go stale.

Because the phishing sample comes FROM the blocklist, the blocklist tool knows every
answer. --no-blocklist removes that tool, so the score shows what the agent can tell
from DNS, TLS and HTTP alone. That second number is the honest one.
"""

import argparse
import asyncio
import json
import random
import time
from pathlib import Path

from domain_signals.agent import assess_domain
from domain_signals.check import DEFAULT_COLLECTORS
from domain_signals.collectors.blocklist import DEFAULT_BLOCKLIST
from domain_signals.evaluate import is_correct, score

HERE = Path(__file__).parent
CONCURRENCY = 4


def load_clean(n: int) -> list[str]:
    lines = (HERE / "clean_domains.txt").read_text(encoding="utf-8").splitlines()
    domains = [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    return domains[:n]


async def sample_phishing(n: int, seed: int) -> list[str]:
    listed = sorted(await DEFAULT_BLOCKLIST.get())
    return random.Random(seed).sample(listed, n)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phishing", type=int, default=10)
    parser.add_argument("--clean", type=int, default=10)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--no-blocklist", action="store_true")
    parser.add_argument("--provider", choices=["gemini", "claude"], default="gemini")
    args = parser.parse_args()
    # Gemini's free tier allows only a few requests per minute: one domain at a time.
    concurrency = 1 if args.provider == "gemini" else CONCURRENCY

    collectors = dict(DEFAULT_COLLECTORS)
    if args.no_blocklist:
        collectors.pop("blocklist")

    cases = [(d, "phishing") for d in await sample_phishing(args.phishing, args.seed)]
    cases += [(d, "clean") for d in load_clean(args.clean)]

    stamp = time.strftime("%Y%m%d-%H%M%S")
    trace_path = HERE.parent / "traces" / f"eval-{stamp}.jsonl"
    limit = asyncio.Semaphore(concurrency)

    async def run_one(domain: str, label: str) -> dict:
        async with limit:
            result = await assess_domain(
                domain, provider=args.provider, collectors=collectors, trace_path=trace_path
            )
        row = {"label": label, **result}
        mark = "OK " if is_correct(label, row["verdict"]) else "XX "
        print(mark, label.ljust(8), str(row["verdict"]).ljust(10), domain)
        return row

    rows = await asyncio.gather(*(run_one(d, label) for d, label in cases))

    print()
    print(json.dumps(score(rows), indent=2))
    print(f"\nTrace: {trace_path}")


if __name__ == "__main__":
    asyncio.run(main())
