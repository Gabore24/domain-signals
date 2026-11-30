"""The agent loop with a scripted fake Claude client: no network, no API key, no cost.

The fake returns pre-written responses in order and records every request, so the tests
check what the loop does with them: runs the tools, sends results back, stops on a verdict.
"""

import json
from types import SimpleNamespace

from domain_signals.agent import MAX_TURNS, assess_domain


def tool_use(name, id_, input_=None):
    return SimpleNamespace(type="tool_use", name=name, id=id_, input=input_ or {})


def text(t):
    return SimpleNamespace(type="text", text=t)


def response(*blocks, stop_reason="tool_use"):
    return SimpleNamespace(
        content=list(blocks),
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=100, output_tokens=20),
    )


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        # Copy the list: the agent keeps appending to the same one after this call.
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


VERDICT = {"verdict": "phishing", "confidence": "high", "reasons": ["on blocklist"]}


async def listed(domain):
    return {"domain": domain, "error": None, "listed": True}


async def ok_dns(domain):
    return {"domain": domain, "error": None, "a": ["1.2.3.4"]}


async def test_calls_tools_then_returns_verdict(tmp_path):
    client = FakeClient(
        [
            response(tool_use("check_blocklist", "t1"), tool_use("check_dns", "t2")),
            response(tool_use("submit_verdict", "t3", VERDICT)),
        ]
    )
    trace_file = tmp_path / "trace.jsonl"
    result = await assess_domain(
        "bad.example",
        provider="claude",
        client=client,
        collectors={"blocklist": listed, "dns": ok_dns},
        trace_path=trace_file,
    )

    assert result["verdict"] == "phishing"
    assert result["tool_calls"] == 2
    assert result["turns"] == 2

    # Both tool results went back in one user message, matched to their ids.
    results_msg = client.requests[1]["messages"][-1]
    assert results_msg["role"] == "user"
    ids = [r["tool_use_id"] for r in results_msg["content"]]
    assert ids == ["t1", "t2"]
    first = json.loads(results_msg["content"][0]["content"])
    assert first["status"] == "ok" and first["data"]["listed"] is True

    events = [json.loads(line)["event"] for line in trace_file.read_text().splitlines()]
    assert events == ["start", "model_turn", "tool_call", "tool_call", "model_turn", "verdict"]


async def test_unknown_tool_is_reported_as_error():
    client = FakeClient(
        [
            response(tool_use("check_whois", "t1")),
            response(tool_use("submit_verdict", "t2", VERDICT)),
        ]
    )
    await assess_domain("x.example", provider="claude", client=client, collectors={"dns": ok_dns})

    result_block = client.requests[1]["messages"][-1]["content"][0]
    assert result_block["is_error"] is True


async def test_text_answer_gets_one_nudge_then_fails():
    client = FakeClient(
        [
            response(text("Looks fine to me."), stop_reason="end_turn"),
            response(text("Still fine."), stop_reason="end_turn"),
        ]
    )
    result = await assess_domain(
        "x.example", provider="claude", client=client, collectors={"dns": ok_dns}
    )

    assert result["verdict"] is None
    assert result["error"] == "no verdict submitted"
    assert client.requests[1]["messages"][-1]["content"] == "Call submit_verdict now."


async def test_turn_limit_stops_a_looping_agent():
    client = FakeClient([response(tool_use("check_dns", f"t{i}")) for i in range(MAX_TURNS)])
    result = await assess_domain(
        "x.example", provider="claude", client=client, collectors={"dns": ok_dns}
    )

    assert result["error"] == "turn limit reached"
    assert len(client.requests) == MAX_TURNS


async def test_refusal_stops_without_verdict():
    client = FakeClient([response(stop_reason="refusal")])
    result = await assess_domain(
        "x.example", provider="claude", client=client, collectors={"dns": ok_dns}
    )

    assert result["verdict"] is None
    assert "refusal" in result["error"]
