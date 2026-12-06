# domain-signals

Give it a domain, get back public facts about it in one JSON report:

- **DNS:** A, AAAA, MX, NS, TXT records
- **TLS:** certificate issuer, age, days left
- **HTTP:** status code, redirects, page title, HSTS
- **Blocklist:** is it on a known phishing list?

All four are checked at the same time, each with a 1.5 s limit. If one is slow or
fails, you still get the other three.

## Example

`GET /check/example.com` (shortened):

```json
{
  "domain": "example.com",
  "complete": true,
  "elapsed_ms": 124,
  "sources": {
    "dns":       { "status": "ok", "elapsed_ms": 48,  "data": { "records": { "A": ["104.20.23.154"] } } },
    "tls":       { "status": "ok", "elapsed_ms": 124, "data": { "issuer": "SSL Corporation", "days_left": 89 } },
    "http":      { "status": "ok", "elapsed_ms": 79,  "data": { "status_code": 200, "title": "Example Domain" } },
    "blocklist": { "status": "ok", "elapsed_ms": 0,   "data": { "listed": false } }
  }
}
```

`status` is `ok`, `error` (the source said no, e.g. the domain doesn't exist), `timeout`
(over the limit) or `crashed` (a bug, logged). `complete` is `true` only if all are `ok`.

Each source also has its own endpoint: `/dns/`, `/tls/`, `/http/`, `/blocklist/`.

## How it works

- `asyncio.gather` runs the sources in parallel; `asyncio.wait_for` enforces the limit.
- Collectors return errors as data instead of raising, so one bad source can't break the report.
- The phishing list (~150k domains) is downloaded at startup and refreshed every 4 hours.
- Tests never touch the network: the HTTP client, DNS resolver and clock are passed in, so
  tests can use fake ones.

## Phishing agent

`agent.py` puts an LLM on top of the collectors. The model gets the domain and one tool
per source, decides which to call, then must call `submit_verdict` with a fixed form:
`phishing` / `suspicious` / `clean`, a confidence and short reasons.

- **Manual loop**, so every step can be limited and logged: max 8 model turns, tools run
  in parallel, results go back in one message.
- **Tools take no input.** They always check the requested domain, so text on a hostile
  page (prompt injection) can't make the server fetch other hosts.
- **Two engines** behind one small interface (`engines.py`): Gemini (free tier, default)
  and Claude. Waits and retries when the API says 429 or 503.
- **Trace:** every model turn (tokens), tool call (status, time, data) and verdict is
  written to `traces/*.jsonl`.

### Evaluation

`evals/run_eval.py` runs the agent on labelled domains: hand-picked legitimate sites, and
a random sample of the live phishing blocklist. Since the phishing sample comes *from*
the blocklist, `--no-blocklist` removes that tool so the score reflects DNS, TLS and HTTP
alone.

First run (2026-11-30, `gemini-3.5-flash-lite`, `--no-blocklist`, 10 phishing + 20 clean):
**29 / 30 correct**, 9 of 10 phishing domains flagged, 0 false alarms.

Known limits of this number:
- One run per domain. The same domain got `clean` in one run and `suspicious` in the
  next, so repeated runs are needed to measure stability.
- The clean set is mostly famous brands the model may simply recognise. Lesser-known
  legitimate domains would be a harder, fairer test.
- 30 domains is a small sample.

## Run

```
uv sync
uv run domain-signals    # API docs at http://localhost:8000/docs
uv run pytest            # no network, no API key needed
```

Agent and eval need `GEMINI_API_KEY` (free at aistudio.google.com) in a `.env` file:

```
uv run domain-signals paypal.com    # one domain: prints the verdict, trace goes to traces/
uv run --env-file .env python evals/run_eval.py --no-blocklist --clean 20
```

Or with Docker: `docker build -t domain-signals .` then `docker run -p 8000:8000 domain-signals`.

Phishing list: [Phishing Army](https://phishing.army/). Built with help from Claude Code.
