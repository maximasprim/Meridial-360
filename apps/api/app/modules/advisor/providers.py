"""AI providers behind one small interface, so the model vendor is a setting and not something wired through the code.

  * DisabledProvider  the default: refuses every call, so nothing can reach an AI service by accident.
  * GeminiProvider    Google's Gemini Developer API (generateContent over REST, with function calling).
  * MockProvider      scripted answers, for tests.

The conversation is kept in a neutral shape (see `Turn`) and translated to the provider's own format at the last moment.
For Gemini that matters in one way: a model turn that made tool calls must be sent back EXACTLY as it was received
(its "thought signatures" ride on those parts), so the raw turn is kept next to the neutral fields and replayed verbatim.

Security: the API key is sent in a header, never in the URL, and is never logged; error messages carry the HTTP status and a
short reason, not the response body.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.config import get_settings

logger = logging.getLogger("advisor.ai")


class AIError(Exception):
    """The AI provider could not answer. `user_message` is safe to show; `retryable` says whether trying again may help."""

    def __init__(self, user_message: str, *, status: int | None = None, retryable: bool = False, fallback_ok: bool = False):
        super().__init__(user_message)
        self.user_message = user_message
        self.status = status
        self.retryable = retryable
        # True only for "the service itself is struggling" (timeout, network, 429, 5xx): the one case where trying a
        # different model is sensible. Never true for a bad key, a bad request, or a blocked answer - another model won't fix those.
        self.fallback_ok = fallback_ok


@dataclass
class ToolDecl:
    """A tool the model may ask for: a name, what it does, and its arguments as a JSON-schema object."""
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    id: str | None = None


@dataclass
class Turn:
    """One step of the conversation, in a provider-neutral shape.

    role "user":  `text`.
    role "model": `text` and/or `tool_calls`; `raw` is the provider's own turn, replayed as-is when present.
    role "tool":  the result of one tool call (`name`, `result`)."""
    role: str
    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    name: str | None = None
    result: Any = None
    raw: dict | None = None


@dataclass
class ProviderResult:
    text: str | None
    tool_calls: list[ToolCall]
    raw: dict | None
    tokens_in: int = 0
    tokens_out: int = 0
    finish_reason: str | None = None


class AIProvider(Protocol):
    name: str
    model: str

    async def generate(self, system: str, history: list[Turn], tools: list[ToolDecl] | None = None,
                       response_schema: dict | None = None, max_output_tokens: int | None = None,
                       temperature: float | None = None) -> ProviderResult: ...


# --------------------------------------------------------------------------------------------------- disabled
class DisabledProvider:
    name = "disabled"
    model = ""

    async def generate(self, *a, **k) -> ProviderResult:
        raise AIError("The AI assistant is not configured on this server.")


# ----------------------------------------------------------------------------------------------------- gemini
class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, model: str, base_url: str, timeout: float = 45.0, transport: httpx.AsyncBaseTransport | None = None,
                 retries: int = 2, backoff: float = 1.0, *, fallback_model: str = "", total_timeout: float | None = None):
        self.api_key, self.model, self.base_url = api_key, model, base_url.rstrip("/")
        self.timeout, self.transport, self.retries, self.backoff = timeout, transport, retries, backoff
        # Optional second model, tried once when the main one is overloaded/unreachable. Off unless a name is given.
        self.fallback_model = (fallback_model or "").strip()
        # Upper bound (seconds) on the WHOLE call - every attempt, every wait, and the fallback. None = no overall limit.
        self.total_timeout = total_timeout
        # The model currently in use by this instance. After a fallback it stays on the fallback for the rest of this
        # instance's life (one advisor request), because a tool-calling conversation carries model-specific "thought
        # signatures" that must go back to the same model that produced them.
        self._active_model = model

    # -- request -----------------------------------------------------------------------------------------
    @staticmethod
    def _contents(history: list[Turn]) -> list[dict]:
        out: list[dict] = []
        for t in history:
            if t.role == "user":
                out.append({"role": "user", "parts": [{"text": t.text or ""}]})
            elif t.role == "model":
                if t.raw is not None:
                    out.append(t.raw)                                    # replayed exactly as received (thought signatures)
                else:
                    parts = ([{"text": t.text}] if t.text else []) + [{"functionCall": {"name": c.name, "args": c.args}} for c in t.tool_calls]
                    out.append({"role": "model", "parts": parts})
            elif t.role == "tool":
                part = {"functionResponse": {"name": t.name, "response": {"result": t.result}}}
                if out and out[-1].get("role") == "user" and out[-1].get("_tool_results"):
                    out[-1]["parts"].append(part)                         # parallel calls: all results in one turn
                else:
                    out.append({"role": "user", "parts": [part], "_tool_results": True})
        for c in out:
            c.pop("_tool_results", None)
        return out

    def build_request(self, system: str, history: list[Turn], tools: list[ToolDecl] | None, response_schema: dict | None,
                      max_output_tokens: int | None, temperature: float | None) -> dict:
        config: dict[str, Any] = {}
        if temperature is not None:
            config["temperature"] = temperature
        if max_output_tokens:
            config["maxOutputTokens"] = max_output_tokens
        if response_schema:
            config["responseMimeType"] = "application/json"
            config["responseJsonSchema"] = response_schema
        body: dict[str, Any] = {"contents": self._contents(history), "systemInstruction": {"parts": [{"text": system}]}}
        if config:
            body["generationConfig"] = config
        if tools:
            body["tools"] = [{"functionDeclarations": [{"name": t.name, "description": t.description, "parameters": t.parameters} for t in tools]}]
            body["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
        return body

    # -- response ----------------------------------------------------------------------------------------
    @staticmethod
    def parse_response(data: dict) -> ProviderResult:
        usage = data.get("usageMetadata") or {}
        tokens_in = int(usage.get("promptTokenCount") or 0)
        tokens_out = int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0)
        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason")
            raise AIError("The AI provider declined to answer that request." + (f" ({reason})" if reason else ""))
        cand = candidates[0]
        content = cand.get("content") or {}
        parts = content.get("parts") or []
        text = "".join(p.get("text", "") for p in parts if "text" in p and not p.get("thought")) or None
        calls = [ToolCall(name=p["functionCall"]["name"], args=dict(p["functionCall"].get("args") or {}), id=p["functionCall"].get("id"))
                 for p in parts if "functionCall" in p]
        finish = cand.get("finishReason")
        if not text and not calls:
            raise AIError("The AI provider returned an empty answer" + (f" ({finish})." if finish else "."), retryable=True)
        raw = {"role": "model", "parts": parts} if calls else None        # only tool-calling turns need replaying verbatim
        return ProviderResult(text=text, tool_calls=calls, raw=raw, tokens_in=tokens_in, tokens_out=tokens_out, finish_reason=finish)

    # -- call --------------------------------------------------------------------------------------------
    async def generate(self, system: str, history: list[Turn], tools: list[ToolDecl] | None = None,
                       response_schema: dict | None = None, max_output_tokens: int | None = None,
                       temperature: float | None = None) -> ProviderResult:
        if not self.api_key:
            raise AIError("The AI assistant has no API key configured on this server.")
        body = self.build_request(system, history, tools, response_schema, max_output_tokens, temperature)
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        start = time.monotonic()
        deadline = (start + self.total_timeout) if self.total_timeout else None
        # Fall back only if: one is configured and is a different model, and the conversation has no replayed model
        # turns (their thought signatures belong to the model that wrote them; another model may reject them).
        fb = self.fallback_model
        fallback_possible = bool(fb and fb != self._active_model and not any(t.raw for t in history))
        primary_deadline = deadline
        if fallback_possible and deadline is not None:
            primary_deadline = start + (deadline - start) * 0.5         # the main model gets half the time; the rest is kept for the fallback
        try:
            # With a fallback available, don't keep retrying a model that is hanging or overloaded: switch straight away.
            return await self._call_model(self._active_model, body, headers, self.retries, primary_deadline, switch_on_overload=fallback_possible)
        except AIError as primary_err:
            if not (fallback_possible and primary_err.fallback_ok):
                if primary_err.fallback_ok and not fb:
                    logger.warning("AI model %s is unavailable and no fallback is configured (set AI_FALLBACK_MODEL to enable one)", self._active_model)
                raise
            if deadline is not None and deadline - time.monotonic() < 3:
                raise
            logger.warning("AI model %s unavailable (%s); trying fallback model %s", self._active_model, primary_err.user_message, fb)
            try:
                result = await self._call_model(fb, body, headers, min(self.retries, 1), deadline)
            except AIError as fb_err:
                logger.warning("AI fallback model %s also failed: %s", fb, fb_err.user_message)
                raise primary_err
            self._active_model = fb
            return result

    def _attempt_timeout(self, deadline: float | None) -> httpx.Timeout:
        t = self.timeout
        if deadline is not None:
            t = max(1.0, min(t, deadline - time.monotonic()))        # never let one attempt run past the overall limit
        return httpx.Timeout(t, connect=min(10.0, t))

    async def _call_model(self, model: str, body: dict, headers: dict, retries: int, deadline: float | None,
                          switch_on_overload: bool = False) -> ProviderResult:
        url = f"{self.base_url}/models/{model}:generateContent"
        last: AIError | None = None
        for attempt in range(retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self._attempt_timeout(deadline), transport=self.transport) as client:
                    resp = await client.post(url, json=body, headers=headers)
            except httpx.TimeoutException:
                last = AIError("The AI provider took too long to answer. Please try again.", retryable=True, fallback_ok=True)
            except httpx.HTTPError as exc:
                last = AIError(f"Could not reach the AI provider ({type(exc).__name__}).", retryable=True, fallback_ok=True)
            else:
                if resp.status_code == 200:
                    try:
                        return self.parse_response(resp.json())
                    except AIError as exc:
                        if not exc.retryable or attempt == retries:
                            raise
                        last = exc
                else:
                    last = self._http_error(resp.status_code)
                    if not last.retryable:
                        raise last
            if switch_on_overload and last is not None and last.fallback_ok:
                break                                                 # overloaded/hung: the caller will try the fallback model instead
            if attempt < retries:
                delay = self.backoff * (2 ** attempt)
                delay += delay * random.random() * 0.25               # a little jitter so retries don't all land together
                if deadline is not None and time.monotonic() + delay >= deadline:
                    break                                             # out of time: stop retrying, report what we have
                await asyncio.sleep(delay)
        assert last is not None
        logger.warning("AI call failed after retries (model %s): %s", model, last.user_message)
        raise last

    @staticmethod
    def _http_error(status: int) -> AIError:
        if status in (401, 403):
            return AIError("The AI provider rejected the API key (or the key may not be allowed to use this model).", status=status)
        if status == 404:
            return AIError("The AI model was not found. Check the model name in the server settings.", status=status)
        if status == 400:
            return AIError("The AI provider could not understand the request.", status=status)
        if status == 429:
            return AIError("The AI provider is busy or the usage limit was reached. Try again shortly.", status=status, retryable=True, fallback_ok=True)
        if status >= 500:
            return AIError(f"The AI service is busy right now (HTTP {status}). Please try again in a minute.", status=status, retryable=True, fallback_ok=True)
        return AIError(f"The AI provider had a problem (HTTP {status}).", status=status)


# ------------------------------------------------------------------------------------------------------- mock
class MockProvider:
    """Scripted provider for tests: pass a list of ProviderResult (or exceptions) returned in order, or a callable."""
    name = "mock"
    model = "mock-model"

    def __init__(self, script):
        self.script = script
        self.calls: list[dict] = []

    async def generate(self, system: str, history: list[Turn], tools=None, response_schema=None, max_output_tokens=None, temperature=None) -> ProviderResult:
        self.calls.append({"system": system, "history": list(history), "tools": [t.name for t in tools] if tools else None,
                           "response_schema": response_schema})
        step = self.script(self.calls[-1]) if callable(self.script) else self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


# ----------------------------------------------------------------------------------------------------- factory
_override: AIProvider | None = None


def set_provider_for_tests(provider: AIProvider | None) -> None:
    global _override
    _override = provider


def get_provider() -> AIProvider:
    if _override is not None:
        return _override
    s = get_settings()
    if s.AI_PROVIDER == "gemini":
        return GeminiProvider(s.GEMINI_API_KEY, s.AI_MODEL, s.AI_BASE_URL, s.AI_TIMEOUT_SECONDS,
                              fallback_model=getattr(s, "AI_FALLBACK_MODEL", "") or "",
                              total_timeout=getattr(s, "AI_TOTAL_TIMEOUT_SECONDS", None))
    return DisabledProvider()


def provider_configured() -> bool:
    p = get_provider()
    if p.name == "disabled":
        return False
    if p.name == "gemini":
        return bool(get_settings().GEMINI_API_KEY)
    return True
