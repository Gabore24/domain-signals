"""The same agent loop on the Gemini engine, with a scripted fake Gemini client."""

from types import SimpleNamespace

from google.genai import types

from domain_signals.agent import assess_domain


def gemini_response(*calls, finish="STOP"):
    function_calls = [types.FunctionCall(id=i, name=n, args=a) for i, n, a in calls]
    content = types.Content(
        role="model", parts=[types.Part(function_call=fc) for fc in function_calls]
    )
    return SimpleNamespace(
        function_calls=function_calls or None,
        candidates=[SimpleNamespace(content=content, finish_reason=types.FinishReason[finish])],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=100, candidates_token_count=20, thoughts_token_count=5
        ),
    )


class FakeGemini:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self._generate))

    async def _generate(self, model, contents, config):
        self.requests.append(list(contents))
        return self.responses.pop(0)


async def ok_dns(domain):
    return {"domain": domain, "error": None, "a": ["1.2.3.4"]}


VERDICT = {"verdict": "clean", "confidence": "medium", "reasons": ["normal DNS"]}


async def test_gemini_tool_call_then_verdict():
    client = FakeGemini(
        [
            gemini_response(("c1", "check_dns", {})),
            gemini_response(("c2", "submit_verdict", VERDICT)),
        ]
    )
    result = await assess_domain("x.example", client=client, collectors={"dns": ok_dns})

    assert result["verdict"] == "clean"
    # Second request: user prompt, model's call, then our function response.
    sent = client.requests[1]
    response_part = sent[-1].parts[0].function_response
    assert response_part.name == "check_dns"
    assert response_part.id == "c1"
    assert response_part.response["result"]["status"] == "ok"


async def test_gemini_bad_verdict_is_sent_back_as_error():
    bad = {"verdict": "maybe", "confidence": "high", "reasons": []}
    client = FakeGemini(
        [
            gemini_response(("c1", "submit_verdict", bad)),
            gemini_response(("c2", "submit_verdict", VERDICT)),
        ]
    )
    result = await assess_domain("x.example", client=client, collectors={"dns": ok_dns})

    assert result["verdict"] == "clean"
    error_part = client.requests[1][-1].parts[0].function_response
    assert "error" in error_part.response


async def test_gemini_safety_block_is_a_refusal():
    client = FakeGemini([gemini_response(finish="SAFETY")])
    result = await assess_domain("x.example", client=client, collectors={"dns": ok_dns})

    assert result["error"] == "model stopped: refusal"
