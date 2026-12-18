"""The AI provider layer: the Gemini request and response handling, retries and errors, and that nothing is configured by default."""
import json
import time
from types import SimpleNamespace

import httpx
import pytest

from app.modules.advisor import providers as P
from app.modules.advisor.providers import AIError, GeminiProvider, ProviderResult, ToolCall, ToolDecl, Turn

pytestmark = pytest.mark.asyncio
KEY = "AIza-test-secret-key"
TOOL = ToolDecl("get_thing", "Gets a thing", {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]})


def _provider(handler, **kw):
    return GeminiProvider(KEY, "gemini-test", "https://example.test/v1beta", timeout=5, transport=httpx.MockTransport(handler), backoff=0, **kw)


def _ok(parts, usage=None, finish="STOP"):
    return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": finish}],
                                     "usageMetadata": usage or {"promptTokenCount": 10, "candidatesTokenCount": 5}})


# ------------------------------------------------------------------------------------------------ the request
async def test_the_request_follows_the_gemini_format_and_keeps_the_key_out_of_the_url():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["headers"], seen["body"] = str(req.url), req.headers, json.loads(req.content)
        return _ok([{"text": "hello"}])

    out = await _provider(handler).generate("Be brief.", [Turn("user", text="hi")], tools=[TOOL], response_schema={"type": "object"},
                                            max_output_tokens=300, temperature=0.1)
    assert out.text == "hello" and (out.tokens_in, out.tokens_out) == (10, 5)
    assert seen["url"] == "https://example.test/v1beta/models/gemini-test:generateContent" and KEY not in seen["url"]
    assert seen["headers"]["x-goog-api-key"] == KEY
    b = seen["body"]
    assert b["systemInstruction"] == {"parts": [{"text": "Be brief."}]}
    assert b["contents"] == [{"role": "user", "parts": [{"text": "hi"}]}]
    assert b["tools"] == [{"functionDeclarations": [{"name": "get_thing", "description": "Gets a thing", "parameters": TOOL.parameters}]}]
    assert b["toolConfig"] == {"functionCallingConfig": {"mode": "AUTO"}}
    assert b["generationConfig"] == {"temperature": 0.1, "maxOutputTokens": 300, "responseMimeType": "application/json",
                                     "responseJsonSchema": {"type": "object"}}


async def test_no_tools_and_no_schema_means_a_plain_request():
    body = GeminiProvider(KEY, "m", "https://x").build_request("s", [Turn("user", text="q")], None, None, None, None)
    assert set(body) == {"contents", "systemInstruction"}


async def test_a_tool_turn_is_replayed_exactly_and_parallel_results_share_one_turn():
    raw = {"role": "model", "parts": [{"functionCall": {"name": "get_thing", "args": {"n": 1}}, "thoughtSignature": "SIG-1"},
                                      {"functionCall": {"name": "get_thing", "args": {"n": 2}}}]}
    history = [Turn("user", text="go"),
               Turn("model", tool_calls=[ToolCall("get_thing", {"n": 1}), ToolCall("get_thing", {"n": 2})], raw=raw),
               Turn("tool", name="get_thing", result={"v": 1}), Turn("tool", name="get_thing", result={"v": 2})]
    contents = GeminiProvider._contents(history)
    assert contents[1] == raw and contents[1]["parts"][0]["thoughtSignature"] == "SIG-1"        # signatures survive
    assert len(contents) == 3 and contents[2]["role"] == "user"
    assert [p["functionResponse"]["response"]["result"] for p in contents[2]["parts"]] == [{"v": 1}, {"v": 2}]
    assert "_tool_results" not in contents[2]


# ----------------------------------------------------------------------------------------------- the response
async def test_function_calls_are_parsed_and_the_turn_is_kept_for_replay():
    parts = [{"functionCall": {"name": "get_thing", "args": {"n": 3}, "id": "c1"}, "thoughtSignature": "S"}]
    out = GeminiProvider.parse_response({"candidates": [{"content": {"role": "model", "parts": parts}}],
                                         "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 2, "thoughtsTokenCount": 11}})
    assert out.text is None and out.tool_calls == [ToolCall("get_thing", {"n": 3}, "c1")]
    assert out.raw == {"role": "model", "parts": parts}
    assert (out.tokens_in, out.tokens_out) == (7, 13)                                          # thinking tokens are billed as output


async def test_thought_summaries_are_not_shown_as_the_answer_and_a_plain_answer_has_no_raw_turn():
    out = GeminiProvider.parse_response({"candidates": [{"content": {"role": "model", "parts": [{"text": "thinking...", "thought": True}, {"text": "The answer."}]}}]})
    assert out.text == "The answer." and out.raw is None


async def test_a_blocked_or_empty_answer_is_a_clear_error():
    with pytest.raises(AIError, match="declined"):
        GeminiProvider.parse_response({"promptFeedback": {"blockReason": "SAFETY"}})
    with pytest.raises(AIError) as e:
        GeminiProvider.parse_response({"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}]})
    assert e.value.retryable and "MAX_TOKENS" in e.value.user_message


# ------------------------------------------------------------------------------------- retries and error handling
async def test_a_rate_limit_is_retried_and_then_succeeds():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(429, text="slow down") if len(calls) == 1 else _ok([{"text": "ok"}])

    assert (await _provider(handler).generate("s", [Turn("user", text="q")])).text == "ok" and len(calls) == 2


@pytest.mark.parametrize("status,words", [(401, "API key"), (403, "API key"), (404, "model was not found"), (400, "understand")])
async def test_client_errors_are_not_retried_and_do_not_leak_the_key_or_body(status, words):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(status, text=f"secret body mentioning {KEY}")

    with pytest.raises(AIError) as e:
        await _provider(handler).generate("s", [Turn("user", text="q")])
    assert len(calls) == 1 and words in e.value.user_message and KEY not in e.value.user_message and "secret body" not in e.value.user_message


async def test_server_errors_give_up_after_the_retries_and_timeouts_are_explained():
    calls = []

    def server(req):
        calls.append(1)
        return httpx.Response(503)

    with pytest.raises(AIError, match="HTTP 503"):
        await _provider(server, retries=2).generate("s", [Turn("user", text="q")])
    assert len(calls) == 3

    def slow(req):
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(AIError, match="too long"):
        await _provider(slow, retries=1).generate("s", [Turn("user", text="q")])


async def test_without_a_key_no_request_is_made_at_all():
    def handler(req):
        raise AssertionError("a request was made")

    with pytest.raises(AIError, match="no API key"):
        await GeminiProvider("", "m", "https://x", transport=httpx.MockTransport(handler)).generate("s", [Turn("user", text="q")])


# ---------------------------------------------------------------------------------------------------- the factory
async def test_nothing_is_configured_by_default_and_the_disabled_provider_refuses(monkeypatch):
    P.set_provider_for_tests(None)
    monkeypatch.setattr(P, "get_settings", lambda: SimpleNamespace(AI_PROVIDER="disabled", GEMINI_API_KEY="", AI_MODEL="m", AI_BASE_URL="u", AI_TIMEOUT_SECONDS=1))
    assert P.get_provider().name == "disabled" and P.provider_configured() is False
    with pytest.raises(AIError, match="not configured"):
        await P.get_provider().generate("s", [])
    monkeypatch.setattr(P, "get_settings", lambda: SimpleNamespace(AI_PROVIDER="gemini", GEMINI_API_KEY="", AI_MODEL="m", AI_BASE_URL="u", AI_TIMEOUT_SECONDS=1))
    assert P.get_provider().name == "gemini" and P.provider_configured() is False          # selected but no key: still not usable
    monkeypatch.setattr(P, "get_settings", lambda: SimpleNamespace(AI_PROVIDER="gemini", GEMINI_API_KEY="k", AI_MODEL="m", AI_BASE_URL="u", AI_TIMEOUT_SECONDS=1))
    assert P.provider_configured() is True


async def test_the_default_settings_leave_the_assistant_off():
    from app.core.config import Settings
    s = Settings(_env_file=None)
    assert s.AI_PROVIDER == "disabled" and s.GEMINI_API_KEY == ""


# ------------------------------------------------------------------------- resilience: fallback model and time cap
def _models_called(calls):
    return [u.split("/models/")[1].split(":")[0] for u in calls]


async def test_an_overloaded_model_falls_back_to_the_second_model_and_stays_there_for_that_request():
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(503) if "gemini-test" in str(req.url) and "fallback" not in str(req.url) else _ok([{"text": "from fallback"}])

    p = _provider(handler, retries=2, fallback_model="gemini-fallback")
    out = await p.generate("s", [Turn("user", text="q")])
    assert out.text == "from fallback"
    assert _models_called(calls) == ["gemini-test", "gemini-fallback"]                  # one try on the struggling main model, then straight to the fallback
    calls.clear()
    await p.generate("s", [Turn("user", text="q2")])
    assert _models_called(calls) == ["gemini-fallback"]                                 # the same request keeps using the model that answered
    assert p.model == "gemini-test"                                                     # the configured model name is not rewritten


async def test_no_fallback_is_tried_unless_one_is_configured():
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(503)

    with pytest.raises(AIError, match="HTTP 503"):
        await _provider(handler, retries=2).generate("s", [Turn("user", text="q")])
    assert _models_called(calls) == ["gemini-test"] * 3


@pytest.mark.parametrize("status", [401, 403, 404, 400])
async def test_a_bad_key_or_request_never_triggers_the_fallback(status):
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(status)

    with pytest.raises(AIError):
        await _provider(handler, fallback_model="gemini-fallback").generate("s", [Turn("user", text="q")])
    assert _models_called(calls) == ["gemini-test"]


async def test_a_conversation_with_replayed_model_turns_is_not_moved_to_another_model():
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(503)

    raw = {"role": "model", "parts": [{"functionCall": {"name": "get_thing", "args": {"n": 1}}, "thoughtSignature": "SIG"}]}
    history = [Turn("user", text="go"), Turn("model", tool_calls=[ToolCall("get_thing", {"n": 1})], raw=raw),
               Turn("tool", name="get_thing", result={"v": 1})]
    with pytest.raises(AIError):
        await _provider(handler, retries=0, fallback_model="gemini-fallback").generate("s", history)
    assert _models_called(calls) == ["gemini-test"]                                     # signatures belong to the model that wrote them


async def test_if_the_fallback_fails_too_the_original_error_is_reported():
    def handler(req):
        return httpx.Response(503) if "gemini-fallback" not in str(req.url) else httpx.Response(429)

    with pytest.raises(AIError, match="HTTP 503"):
        await _provider(handler, retries=0, fallback_model="gemini-fallback").generate("s", [Turn("user", text="q")])


async def test_timeouts_also_use_the_fallback():
    def handler(req):
        if "gemini-fallback" in str(req.url):
            return _ok([{"text": "ok"}])
        raise httpx.ReadTimeout("slow", request=req)

    out = await _provider(handler, retries=0, fallback_model="gemini-fallback").generate("s", [Turn("user", text="q")])
    assert out.text == "ok"


async def test_the_total_time_cap_stops_retries_early():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503)

    t0 = time.monotonic()
    p = GeminiProvider(KEY, "gemini-test", "https://example.test/v1beta", timeout=5, transport=httpx.MockTransport(handler),
                       retries=5, backoff=30, total_timeout=2)
    with pytest.raises(AIError, match="HTTP 503"):
        await p.generate("s", [Turn("user", text="q")])
    assert len(calls) == 1 and time.monotonic() - t0 < 2                                # would have waited 30s+ without the cap


async def test_a_busy_service_gets_a_plain_message_and_the_new_settings_default_safely(monkeypatch):
    err = GeminiProvider._http_error(503)
    assert "busy" in err.user_message and "HTTP 503" in err.user_message and err.retryable and err.fallback_ok
    assert GeminiProvider._http_error(401).fallback_ok is False
    from app.core.config import Settings
    s = Settings(_env_file=None)
    assert s.AI_FALLBACK_MODEL == "" and s.AI_TOTAL_TIMEOUT_SECONDS == 60.0               # fallback is off unless configured


async def test_the_factory_passes_the_new_settings_and_still_works_with_a_minimal_settings_object(monkeypatch):
    P.set_provider_for_tests(None)
    base = dict(AI_PROVIDER="gemini", GEMINI_API_KEY="k", AI_MODEL="m", AI_BASE_URL="u", AI_TIMEOUT_SECONDS=1)
    monkeypatch.setattr(P, "get_settings", lambda: SimpleNamespace(**base))                 # an older/minimal settings object
    assert P.get_provider().fallback_model == "" and P.get_provider().total_timeout is None
    monkeypatch.setattr(P, "get_settings", lambda: SimpleNamespace(**base, AI_FALLBACK_MODEL="fb", AI_TOTAL_TIMEOUT_SECONDS=42))
    assert P.get_provider().fallback_model == "fb" and P.get_provider().total_timeout == 42


# ------------------------------------------------ regression: a hanging main model must not use up the fallback's time
class _Clock:
    t = 0.0


def _fake_clock(monkeypatch):
    clock = _Clock()
    clock.t = 0.0
    monkeypatch.setattr(P, "time", SimpleNamespace(monotonic=lambda: clock.t))            # only this module's clock; asyncio is untouched
    return clock


async def test_a_hanging_main_model_still_leaves_time_for_the_fallback(monkeypatch):
    """The real incident: main model hangs for the whole per-attempt timeout, then 503s, then hangs again."""
    clock = _fake_clock(monkeypatch)
    calls = []

    def handler(req):
        model = str(req.url).split("/models/")[1].split(":")[0]
        read = req.extensions["timeout"]["read"]
        calls.append((model, read))
        if model == "gemini-fallback":
            return _ok([{"text": "from fallback"}])
        clock.t += read                                              # the main model made us wait the full timeout
        raise httpx.ReadTimeout("hung", request=req)

    p = GeminiProvider(KEY, "gemini-test", "https://example.test/v1beta", timeout=45, transport=httpx.MockTransport(handler),
                       retries=2, backoff=0, fallback_model="gemini-fallback", total_timeout=60)
    out = await p.generate("s", [Turn("user", text="q")])
    assert out.text == "from fallback"
    assert calls[0][0] == "gemini-test" and calls[0][1] <= 30.001                     # main model only gets half the budget...
    assert calls[-1][0] == "gemini-fallback" and calls[-1][1] >= 25                   # ...so the fallback has real time to answer
    assert [m for m, _ in calls].count("gemini-test") == 1                            # and a struggling model is not retried when a fallback exists


async def test_an_empty_answer_is_still_retried_on_the_main_model_even_with_a_fallback():
    calls = []

    def handler(req):
        calls.append(str(req.url))
        if len(calls) == 1:
            return httpx.Response(200, json={"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}]})
        return _ok([{"text": "second try"}])

    out = await _provider(handler, retries=2, fallback_model="gemini-fallback").generate("s", [Turn("user", text="q")])
    assert out.text == "second try" and _models_called(calls) == ["gemini-test", "gemini-test"]
