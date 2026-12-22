"""The running chat with the advisor: one private thread per person, kept as the advisor's memory - with a scripted stand-in for the AI."""
import pytest
from sqlalchemy import text

from app.modules.advisor import chat
from app.modules.advisor import providers as P
from app.modules.advisor.providers import AIError, MockProvider, ProviderResult, ToolCall
from tests.test_roles_management import _owner, _roles, _staff

pytestmark = pytest.mark.asyncio
BASE = "/api/v1/advisor"


@pytest.fixture(autouse=True)
def _no_real_provider():
    P.set_provider_for_tests(None)
    yield
    P.set_provider_for_tests(None)


def _use(script) -> MockProvider:
    provider = MockProvider(script)
    P.set_provider_for_tests(provider)
    return provider


def _text(s, tin=10, tout=5):
    return ProviderResult(text=s, tool_calls=[], raw=None, tokens_in=tin, tokens_out=tout)


def _call(name, args=None):
    return ProviderResult(text=None, tool_calls=[ToolCall(name, args or {})], tokens_in=20, tokens_out=3,
                          raw={"role": "model", "parts": [{"functionCall": {"name": name, "args": args or {}}, "thoughtSignature": "SIG"}]})


async def _ready(client, name="Chat Farm", email="chat@example.com"):
    h = await _owner(client, name, email)
    assert (await client.put(f"{BASE}/settings", headers=h, json={"ai_enabled": True})).status_code == 200
    return h


async def _say(client, h, msg):
    return await client.post(f"{BASE}/chat", headers=h, json={"text": msg})


# ------------------------------------------------------------------------------------------------ sending and history
async def test_a_message_is_answered_and_both_are_saved_in_order(client):
    h = await _ready(client)
    _use([_text("You have 12 cattle.")])
    r = await _say(client, h, "How many cattle do I have?")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["user"]["role"], body["user"]["text"]) == ("user", "How many cattle do I have?")
    assert (body["assistant"]["role"], body["assistant"]["text"]) == ("assistant", "You have 12 cattle.")
    assert body["user"]["seq"] < body["assistant"]["seq"]
    page = (await client.get(f"{BASE}/chat", headers=h)).json()
    assert [m["role"] for m in page["messages"]] == ["user", "assistant"] and page["has_more"] is False
    assert page["messages"][1]["text"] == "You have 12 cattle."


async def test_what_the_answer_looked_at_is_kept_without_repeats(client):
    h = await _ready(client, "Tools Chat Farm", "tools-chat@example.com")
    _use([_call("get_insights"), _call("get_insights"), _text("Here is what I found.")])
    body = (await _say(client, h, "What needs attention?")).json()
    assert body["assistant"]["tools_used"] == ["get_insights"]


async def test_the_answer_is_still_logged_in_history_like_an_ask(client):
    h = await _ready(client, "Log Chat Farm", "log-chat@example.com")
    _use([_text("All good.")])
    await _say(client, h, "Anything wrong?")
    logged = (await client.get(f"{BASE}/recommendations", headers=h, params={"kind": "ask"})).json()
    assert len(logged) == 1 and logged[0]["title"] == "Anything wrong?"


# ----------------------------------------------------------------------------------------------------------- memory
async def test_the_advisor_is_shown_the_conversation_so_far(client):
    h = await _ready(client, "Memory Farm", "memory@example.com")
    provider = _use([_text("You have 12 cattle."), _text("Eight are heifers.")])
    await _say(client, h, "How many cattle do I have?")
    await _say(client, h, "And how many of those are heifers?")
    first, second = provider.calls[0], provider.calls[1]
    assert first["history"] == [] or all(t.role == "user" for t in first["history"])           # nothing earlier on the first message
    assert [(t.role, t.text) for t in second["history"][:2]] == [("user", "How many cattle do I have?"), ("model", "You have 12 cattle.")]
    # the new question is the last turn, and the note about stale figures is only added once there IS an earlier conversation
    assert second["history"][-1].role == "user" and "heifers" in second["history"][-1].text and "may be out of date" in second["history"][-1].text
    assert "may be out of date" not in first["history"][-1].text


async def test_memory_comes_from_the_server_so_a_refresh_or_another_device_still_has_it(client):
    h = await _ready(client, "Device Farm", "device@example.com")
    provider = _use([_text("One."), _text("Two.")])
    await _say(client, h, "first question")
    # a brand-new "device" is just another request with the same login: nothing is sent from the browser
    await _say(client, h, "second question")
    assert any(t.text == "first question" for t in provider.calls[1]["history"])


async def test_memory_is_limited_to_a_size_budget_newest_first_and_opens_on_the_persons_turn(client):
    h = await _ready(client, "Budget Farm", "budget@example.com")
    big = "x" * 1900
    provider = _use(lambda call: _text(big))
    for i in range(10):
        assert (await _say(client, h, f"question {i} " + "y" * 900)).status_code == 200
    history = provider.calls[-1]["history"]
    replayed = sum(len(t.text or "") for t in history[:-1])                                     # everything but the new question
    assert replayed <= chat.MAX_MEMORY_CHARS and len(history) - 1 <= chat.MAX_MEMORY_MESSAGES
    assert history[0].role == "user"
    assert any("question 8" in (t.text or "") for t in history)                                 # the newest exchange is kept
    assert not any("question 0" in (t.text or "") for t in history)                             # the oldest was dropped
    assert all(len(t.text) <= chat.MAX_MESSAGE_CHARS + 1 for t in history[:-1])


async def test_clearing_the_chat_wipes_the_memory_but_not_the_history_log(client):
    h = await _ready(client, "Clear Farm", "clear@example.com")
    provider = _use([_text("A."), _text("B.")])
    await _say(client, h, "remember the blue tractor")
    assert (await client.delete(f"{BASE}/chat", headers=h)).status_code == 204
    assert (await client.get(f"{BASE}/chat", headers=h)).json() == {"messages": [], "has_more": False}
    await _say(client, h, "what did I say before?")
    assert not any("blue tractor" in (t.text or "") for t in provider.calls[1]["history"])
    assert len((await client.get(f"{BASE}/recommendations", headers=h, params={"kind": "ask"})).json()) == 2     # the History tab still has both


# ------------------------------------------------------------------------------------------------------- privacy
async def test_each_person_has_their_own_private_conversation(client):
    h = await _ready(client, "Private Farm", "private@example.com")
    manager = await _staff(client, h, (await _roles(client, h))["Farm Manager"]["id"], "private-mgr@example.com")
    provider = _use([_text("Owner answer."), _text("Manager answer.")])
    await _say(client, h, "the owner's secret plan")
    await _say(client, manager, "the manager asks")
    assert not any("secret plan" in (t.text or "") for t in provider.calls[1]["history"])        # the manager's memory has none of the owner's chat
    texts = lambda page: [m["text"] for m in page["messages"]]
    assert texts((await client.get(f"{BASE}/chat", headers=manager)).json()) == ["the manager asks", "Manager answer."]
    assert texts((await client.get(f"{BASE}/chat", headers=h)).json()) == ["the owner's secret plan", "Owner answer."]
    await client.delete(f"{BASE}/chat", headers=manager)                                          # clearing theirs leaves the owner's alone
    assert len((await client.get(f"{BASE}/chat", headers=h)).json()["messages"]) == 2


async def test_another_organisations_chat_is_never_visible(client):
    a = await _ready(client, "Org A Chat", "orga-chat@example.com")
    b = await _ready(client, "Org B Chat", "orgb-chat@example.com")
    _use([_text("A's answer.")])
    await _say(client, a, "A's question")
    assert (await client.get(f"{BASE}/chat", headers=b)).json()["messages"] == []


async def test_only_people_who_may_run_the_ai_can_use_the_chat(client):
    h = await _ready(client, "Perm Chat Farm", "perm-chat@example.com")
    vet = await _staff(client, h, (await _roles(client, h))["Veterinarian"]["id"], "perm-vet@example.com")     # can view the advisor, not run it
    _use([_text("nope")])
    assert (await client.get(f"{BASE}/chat", headers=vet)).status_code == 403
    assert (await _say(client, vet, "hello there")).status_code == 403
    assert (await client.delete(f"{BASE}/chat", headers=vet)).status_code == 403
    assert (await client.get(f"{BASE}/chat")).status_code in (401, 403)


# ---------------------------------------------------------------------------------------------- safeguards and failure
async def test_nothing_is_saved_when_the_ai_fails_and_memory_stays_clean(client):
    h = await _ready(client, "Fail Chat Farm", "fail-chat@example.com")
    provider = _use([AIError("The AI service is busy right now (HTTP 503). Please try again in a minute.", status=503, retryable=True), _text("Fine now.")])
    r = await _say(client, h, "will this work?")
    assert r.status_code == 502 and "busy" in r.json()["detail"]
    assert (await client.get(f"{BASE}/chat", headers=h)).json()["messages"] == []
    assert (await _say(client, h, "try again")).status_code == 200
    assert provider.calls[-1]["history"][0].text != "will this work?"                       # the failed attempt is not in the memory


async def test_an_empty_answer_is_an_error_not_a_blank_bubble(client):
    h = await _ready(client, "Blank Chat Farm", "blank-chat@example.com")
    _use([_text("   ")])
    r = await _say(client, h, "say nothing")
    assert r.status_code == 502 and (await client.get(f"{BASE}/chat", headers=h)).json()["messages"] == []


async def test_the_switch_the_server_and_the_allowance_still_apply(client):
    h = await _owner(client, "Gate Chat Farm", "gate-chat@example.com")
    assert (await _say(client, h, "anyone there?")).status_code in (409, 503)               # AI off, or not configured on this server
    assert (await client.put(f"{BASE}/settings", headers=h, json={"ai_enabled": True})).status_code == 200
    _use(lambda call: _text("ok"))
    from app.core.config import get_settings
    s = get_settings(); old = s.AI_DAILY_REQUEST_CAP; s.AI_DAILY_REQUEST_CAP = 2
    try:
        assert (await _say(client, h, "one one")).status_code == 200
        assert (await _say(client, h, "two two")).status_code == 200
        r = await _say(client, h, "three three")
        assert r.status_code == 429 and len((await client.get(f"{BASE}/chat", headers=h)).json()["messages"]) == 4
    finally:
        s.AI_DAILY_REQUEST_CAP = old


async def test_blank_or_oversized_messages_are_rejected(client):
    h = await _ready(client, "Valid Chat Farm", "valid-chat@example.com")
    _use(lambda call: _text("ok"))
    for bad in ("", "   ", "x" * 1001):
        assert (await _say(client, h, bad)).status_code == 422
    assert (await client.get(f"{BASE}/chat", headers=h, params={"limit": 0})).status_code == 422
    assert (await _say(client, h, "  padded question  ")).json()["user"]["text"] == "padded question"


# ------------------------------------------------------------------------------------------------------------ paging
async def test_earlier_messages_load_in_pages(client):
    h = await _ready(client, "Page Chat Farm", "page-chat@example.com")
    _use(lambda call: _text("answer"))
    for i in range(3):
        await _say(client, h, f"question number {i}")
    newest = (await client.get(f"{BASE}/chat", headers=h, params={"limit": 4})).json()
    assert [m["text"] for m in newest["messages"]] == ["question number 1", "answer", "question number 2", "answer"] and newest["has_more"] is True
    older = (await client.get(f"{BASE}/chat", headers=h, params={"limit": 4, "before": newest["messages"][0]["seq"]})).json()
    assert [m["text"] for m in older["messages"]] == ["question number 0", "answer"] and older["has_more"] is False


async def test_only_the_newest_messages_are_kept(client, monkeypatch):
    h = await _ready(client, "Prune Chat Farm", "prune-chat@example.com")
    monkeypatch.setattr(chat, "MAX_KEPT_MESSAGES", 4)
    _use(lambda call: _text("answer"))
    for i in range(5):
        await _say(client, h, f"question number {i}")
    kept = (await client.get(f"{BASE}/chat", headers=h)).json()["messages"]
    assert len(kept) == 4 and kept[-2]["text"] == "question number 4"


async def test_deleting_a_user_removes_their_conversation(client, engine):
    h = await _ready(client, "Gone Chat Farm", "gone-chat@example.com")
    manager = await _staff(client, h, (await _roles(client, h))["Farm Manager"]["id"], "gone-mgr@example.com")
    _use([_text("hello")])
    await _say(client, manager, "temporary chat")
    async with engine.begin() as c:
        uid = (await c.execute(text("select id from users where email = 'gone-mgr@example.com'"))).scalar_one()
        assert (await c.execute(text("select count(*) from ai_chat_messages where user_id = :u"), {"u": uid})).scalar_one() == 2
        await c.execute(text("delete from refresh_tokens where user_id = :u"), {"u": uid})
        await c.execute(text("delete from user_roles where user_id = :u"), {"u": uid})
        await c.execute(text("delete from users where id = :u"), {"u": uid})
        assert (await c.execute(text("select count(*) from ai_chat_messages where user_id = :u"), {"u": uid})).scalar_one() == 0
