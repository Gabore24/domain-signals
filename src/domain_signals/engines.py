"""The "engines": one class per AI provider, all with the same three methods.

The agent loop (agent.py) only talks to this small interface, so it doesn't care which
model is underneath. Each engine keeps its own conversation history, because Claude and
Gemini store messages in different shapes.

    next_turn()          -> asks the model for its next step, returns a Turn
    add_tool_results(..) -> sends the tool outputs back to the model
    add_user_text(..)    -> sends a plain text message (used for the one nudge)
"""

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class Turn:
    """One model answer, in the same shape for every provider.

    stop: "tool_use" (wants tools), "end_turn" (answered in text), "refusal"
    (a safety filter stopped it), "max_tokens" (ran out of room) or "other".
    """

    stop: str
    calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class ToolResult:
    call: ToolCall
    content: str  # JSON text
    is_error: bool = False


# --- Claude ---------------------------------------------------------------------------

CLAUDE_MODEL = "claude-opus-5-5"


class ClaudeEngine:
    name = "claude"

    def __init__(self, system: str, tools: list[dict], first_message: str, client=None):
        import anthropic

        self.client = client or anthropic.AsyncAnthropic()
        self.system = system
        self.tools = [
            {
                "name": t["name"],
                "description": t["description"],
                "input_schema": t["parameters"],
                **({"strict": True} if t.get("strict") else {}),
            }
            for t in tools
        ]
        self.messages: list[dict[str, Any]] = [{"role": "user", "content": first_message}]

    async def next_turn(self) -> Turn:
        # fallbacks="default": if a safety classifier declines the request, the API
        # re-runs it on a fallback model inside the same call instead of just stopping.
        response = await self.client.beta.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=16000,
            system=self.system,
            tools=self.tools,
            messages=self.messages,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        # Keep the whole content (thinking blocks included): the API needs them back.
        self.messages.append({"role": "assistant", "content": response.content})
        calls = [
            ToolCall(b.id, b.name, dict(b.input)) for b in response.content if b.type == "tool_use"
        ]
        stop = response.stop_reason
        if stop not in ("tool_use", "end_turn", "refusal", "max_tokens"):
            stop = "other"
        return Turn(stop, calls, response.usage.input_tokens, response.usage.output_tokens)

    def add_tool_results(self, results: list[ToolResult]) -> None:
        # All results go back in ONE user message, as the API expects.
        blocks = []
        for r in results:
            block = {"type": "tool_result", "tool_use_id": r.call.id, "content": r.content}
            if r.is_error:
                block["is_error"] = True
            blocks.append(block)
        self.messages.append({"role": "user", "content": blocks})

    def add_user_text(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})


# --- Gemini ---------------------------------------------------------------------------

# Can be overridden with GEMINI_MODEL in .env (e.g. a lighter model when this one is busy).
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
# Free tier allows only a few requests per minute, and busy models answer 503. In both
# cases we wait and try again instead of failing the whole run.
RATE_LIMIT_WAIT = 30
RATE_LIMIT_RETRIES = 3

_GEMINI_REFUSALS = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"}


class GeminiEngine:
    name = "gemini"

    def __init__(self, system: str, tools: list[dict], first_message: str, client=None):
        from google import genai
        from google.genai import types

        self.types = types
        # With no client given, the SDK reads GEMINI_API_KEY from the environment.
        self.client = client or genai.Client()
        declarations = []
        for t in tools:
            params = t["parameters"]
            declarations.append(
                types.FunctionDeclaration(
                    name=t["name"],
                    description=t["description"],
                    # A tool without inputs gets no schema at all.
                    parameters_json_schema=params if params.get("properties") else None,
                )
            )
        self.config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=declarations)],
            # The SDK could run Python functions by itself; we turn that off so our loop
            # stays in charge (limits, logging, parallel runs).
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        self.contents: list[Any] = [
            types.Content(role="user", parts=[types.Part(text=first_message)])
        ]

    async def _generate(self):
        from google.genai import errors

        for attempt in range(RATE_LIMIT_RETRIES + 1):
            try:
                return await self.client.aio.models.generate_content(
                    model=GEMINI_MODEL, contents=self.contents, config=self.config
                )
            except errors.APIError as exc:
                # 429 = too many requests, 503 = model overloaded. Both pass with time.
                if exc.code not in (429, 503) or attempt == RATE_LIMIT_RETRIES:
                    raise
                logger.warning("Gemini busy (%s), waiting %ss", exc.code, RATE_LIMIT_WAIT)
                await asyncio.sleep(RATE_LIMIT_WAIT)

    async def next_turn(self) -> Turn:
        response = await self._generate()
        usage = response.usage_metadata
        tokens_in = (usage.prompt_token_count or 0) if usage else 0
        tokens_out = (
            ((usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0))
            if usage
            else 0
        )

        candidate = response.candidates[0] if response.candidates else None
        if candidate is None or candidate.content is None:
            # A blocked prompt comes back with no candidate at all.
            return Turn("refusal", [], tokens_in, tokens_out)

        # Keep the model's content as-is: it carries "thought signatures" Gemini needs.
        self.contents.append(candidate.content)
        calls = [
            ToolCall(fc.id or "", fc.name, dict(fc.args or {}))
            for fc in response.function_calls or []
        ]
        reason = getattr(candidate.finish_reason, "name", str(candidate.finish_reason))
        if calls:
            stop = "tool_use"
        elif reason in _GEMINI_REFUSALS:
            stop = "refusal"
        elif reason == "MAX_TOKENS":
            stop = "max_tokens"
        elif reason == "STOP":
            stop = "end_turn"
        else:
            stop = "other"
        return Turn(stop, calls, tokens_in, tokens_out)

    def add_tool_results(self, results: list[ToolResult]) -> None:
        types = self.types
        parts = []
        for r in results:
            payload = json.loads(r.content) if not r.is_error else None
            response = {"error": r.content} if r.is_error else {"result": payload}
            parts.append(
                types.Part(
                    function_response=types.FunctionResponse(
                        id=r.call.id or None, name=r.call.name, response=response
                    )
                )
            )
        self.contents.append(types.Content(role="user", parts=parts))

    def add_user_text(self, text: str) -> None:
        types = self.types
        self.contents.append(types.Content(role="user", parts=[types.Part(text=text)]))


ENGINES = {"claude": ClaudeEngine, "gemini": GeminiEngine}
