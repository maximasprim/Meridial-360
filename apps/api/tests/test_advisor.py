"""The Advisor end to end, with a scripted stand-in for the AI provider (no network): consent and caps, what the AI may see,
the agent loop, insights, the ration endpoints and who can see what."""
import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from app.modules.advisor import providers as P
from app.modules.advisor import tools
from app.modules.advisor.providers import AIError, MockProvider, ProviderResult, ToolCall
from app.modules.weights.service import today_local
from tests.test_roles_management import _owner, _roles, _staff

pytestmark = pytest.mark.asyncio
TODAY = today_local()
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


async def _enable(client, h):
    r = await client.put(f"{BASE}/settings", headers=h, json={"ai_enabled": True})
    assert r.status_code == 200, r.text
    return r.json()


# ----- data helpers (the same ways the weights and dairy tests build data)
async def _farm(client, h):
    return (await client.post("/api/v1/farms", json={"name": "Main"}, headers=h)).json()["id"]


async def _animal(client, h, farm, tag, sex="male"):
    r = await client.post("/api/v1/livestock", headers=h, json={"farm_id": farm, "species": "cattle", "sex": sex, "animal_number": tag,
                                                                 "acquisition_date": "2026-09-01", "acquisition_method": "purchased"})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


async def _weigh(client, h, animal, day, kg):
    at = datetime(day.year, day.month, day.day, 9, 0, tzinfo=timezone.utc).isoformat()
    assert (await client.post(f"/api/v1/livestock/{animal}/weights", headers=h, json={"weight_kg": str(kg), "recorded_at": at})).status_code == 201


async def _slow_batch(client, h, name="BATCH A", heads=3):
    """A feedlot batch that is badly behind: delivered long ago with a short plan, gaining 0.3 kg/day."""
    farm = await _farm(client, h)
    batch = (await client.post("/api/v1/feedlot/intake-batches", headers=h, json={"delivered_on": "2026-09-01", "farm_id": farm, "head_purchased": heads,
                                                                                    "name": name, "target_days": 100})).json()
    for i in range(heads):
        a = await _animal(client, h, farm, f"{name[-1]}-{i + 1:03d}")
        await client.post(f"/api/v1/feedlot/intake-batches/{batch['id']}/link", headers=h, json={"animals": [{"animal_id": a, "entry_weight_kg": 200}]})
        await _weigh(client, h, a, TODAY - timedelta(days=10), 212)
        await _weigh(client, h, a, TODAY, 215)
    return batch


# =====================================================================================================  consent and caps
async def test_nothing_reaches_the_ai_unless_the_server_is_configured_and_an_owner_has_switched_it_on(client):
    h = await _owner(client, "Consent Farm", "adv-consent@example.com")
    st = (await client.get(f"{BASE}/status", headers=h)).json()
    assert st["provider"] == "disabled" and st["can_use_ai"] is False and "not set up" in st["unavailable_reason"]
    assert (await client.post(f"{BASE}/ask", headers=h, json={"question": "How are my cattle?"})).status_code == 503

    provider = _use([_text("never used")])                                             # server configured, farm has not agreed
    st = (await client.get(f"{BASE}/status", headers=h)).json()
    assert st["provider_configured"] is True and st["org_enabled"] is False and "owner has not switched" in st["unavailable_reason"]
    assert (await client.post(f"{BASE}/ask", headers=h, json={"question": "How are my cattle?"})).status_code == 409
    assert provider.calls == []                                                          # no farm data left the building

    assert (await _enable(client, h))["can_use_ai"] is True
    provider.script = [_text("Your cattle are fine.")]
    r = await client.post(f"{BASE}/ask", headers=h, json={"question": "How are my cattle?"})
    assert r.status_code == 200 and r.json()["answer"] == "Your cattle are fine."
    off = (await client.put(f"{BASE}/settings", headers=h, json={"ai_enabled": False})).json()
    assert off["can_use_ai"] is False
    assert (await client.post(f"{BASE}/ask", headers=h, json={"question": "Again?"})).status_code == 409


async def test_only_an_owner_can_switch_the_ai_on_and_test_the_connection(client):
    h = await _owner(client, "Owner Only Farm", "adv-owner@example.com")
    manager = await _staff(client, h, (await _roles(client, h))["Farm Manager"]["id"], "adv-manager@example.com")
    assert (await client.put(f"{BASE}/settings", headers=manager, json={"ai_enabled": True})).status_code == 403
    assert (await client.post(f"{BASE}/test", headers=manager)).status_code == 403
    assert (await client.get(f"{BASE}/status", headers=manager)).status_code == 200            # but can see the status
    assert (await client.post(f"{BASE}/test", headers=h)).status_code == 503                    # not configured on the server
    _use([_text("OK")])
    ok = (await client.post(f"{BASE}/test", headers=h)).json()
    assert ok["ok"] is True and ok["model"] == "mock-model" and ok["reply"] == "OK"
    _use([AIError("The AI provider rejected the API key.")])
    r = await client.post(f"{BASE}/test", headers=h)
    assert r.status_code == 502 and "API key" in r.json()["detail"]


async def test_the_daily_allowance_is_enforced_and_counted(client, monkeypatch):
    from app.core.config import get_settings
    h = await _owner(client, "Cap Farm", "adv-cap@example.com")
    await _enable(client, h)
    monkeypatch.setattr(get_settings(), "AI_DAILY_REQUEST_CAP", 2)
    _use(lambda call: _text("answer", tin=100, tout=50))
    assert (await client.post(f"{BASE}/ask", headers=h, json={"question": "one?"})).status_code == 200
    assert (await client.post(f"{BASE}/ask", headers=h, json={"question": "two?"})).status_code == 200
    r = await client.post(f"{BASE}/ask", headers=h, json={"question": "three?"})
    assert r.status_code == 429 and "allowance" in r.json()["detail"]
    usage = (await client.get(f"{BASE}/status", headers=h)).json()["usage"]
    assert usage["requests_today"] == 2 and usage["tokens_month"] == 300
    monkeypatch.setattr(get_settings(), "AI_DAILY_REQUEST_CAP", 200)
    monkeypatch.setattr(get_settings(), "AI_MONTHLY_TOKEN_CAP", 300)
    assert (await client.post(f"{BASE}/ask", headers=h, json={"question": "four?"})).status_code == 429


# ===================================================================================================  insights (no AI)
async def test_insights_work_without_any_ai_and_flag_a_batch_that_is_behind(client):
    h = await _owner(client, "Insight Farm", "adv-insight@example.com")
    await _slow_batch(client, h)
    body = (await client.get(f"{BASE}/insights", headers=h)).json()
    kinds = {f["kind"] for f in body["findings"]}
    assert "batch_behind" in kinds and body["by_severity"]["high"] >= 1 and set(body["areas"]) == {"weights", "dairy", "inventory", "finance", "receivables"}
    behind = next(f for f in body["findings"] if f["kind"] == "batch_behind")
    assert behind["evidence"]["head"] == 3 and behind["evidence"]["behind"] == 3 and behind["actions"] and behind["id"]
    again = (await client.get(f"{BASE}/insights", headers=h)).json()
    assert behind["id"] in {f["id"] for f in again["findings"]}                         # ids are stable between runs
    only = (await client.get(f"{BASE}/insights", headers=h, params={"areas": "finance"})).json()
    assert all(f["area"] == "finance" for f in only["findings"])


async def test_a_person_only_gets_findings_for_the_areas_their_permissions_allow(client):
    h = await _owner(client, "Area Farm", "adv-area@example.com")
    await _slow_batch(client, h)
    await client.post("/api/v1/finance/transactions", headers=h, json={"transaction_type": "expense", "category": "labour", "amount": "90000",
                                                                       "transaction_date": (date.today() - timedelta(days=3)).isoformat()})
    for days in (45, 75, 105):
        await client.post("/api/v1/finance/transactions", headers=h, json={"transaction_type": "expense", "category": "labour", "amount": "10000",
                                                                           "transaction_date": (date.today() - timedelta(days=days)).isoformat()})
    owner_findings = (await client.get(f"{BASE}/insights", headers=h)).json()["findings"]
    assert {"batch_behind", "expense_spike"} <= {f["kind"] for f in owner_findings}

    worker = await _staff(client, h, (await _roles(client, h))["Veterinarian"]["id"], "adv-worker@example.com")     # sees weights, not finance
    body = (await client.get(f"{BASE}/insights", headers=worker)).json()
    assert "finance" not in body["areas"] and all(f["area"] != "finance" for f in body["findings"])
    assert "batch_behind" in {f["kind"] for f in body["findings"]}                        # but their own area is there
    forced = (await client.get(f"{BASE}/insights", headers=worker, params={"areas": "finance"})).json()
    assert forced["findings"] == []                                                      # asking for it does not get it


async def test_feed_running_low_and_overdue_debts_and_a_milk_drop_are_found(client):
    h = await _owner(client, "Mixed Farm", "adv-mixed@example.com")
    item = (await client.post("/api/v1/inventory/items", headers=h, json={"name": "Dairy Meal", "category": "feed", "unit": "kg"})).json()["id"]
    mv = lambda t, q, c=None: client.post(f"/api/v1/inventory/items/{item}/movements", headers=h, json={"movement_type": t, "quantity": str(q), **({"unit_cost": str(c)} if c else {})})
    await mv("purchase", 100, 40)
    await mv("consumption", 95, 40)                                                       # 95 kg used in the last two weeks, 5 kg left
    cust = (await client.post("/api/v1/customers", json={"name": "Kamau Butchery", "phone": "0712345678"}, headers=h)).json()["id"]
    await client.post("/api/v1/receivables/charges", headers=h, json={"customer_id": cust, "amount": 50000, "entry_date": (date.today() - timedelta(days=100)).isoformat(),
                                                                       "description": "Old sale"})
    farm = await _farm(client, h)
    cow = await _animal(client, h, farm, "COW-9", sex="female")
    await client.post(f"/api/v1/livestock/{cow}/dairy/lactation-cycles", headers=h, json={"start_date": "2026-07-01"})
    for back in range(1, 22):
        day = date.today() - timedelta(days=back)
        litres = 9 if back <= 6 else 15                                                  # a week of 9 L after weeks of 15 L
        r = await client.post(f"/api/v1/livestock/{cow}/dairy/milk", headers=h, json={"production_date": day.isoformat(), "session": "morning", "quantity_liters": str(litres)})
        assert r.status_code == 201, r.text
    found = {f["kind"]: f for f in (await client.get(f"{BASE}/insights", headers=h)).json()["findings"]}
    assert found["feed_runway"]["severity"] == "high" and found["feed_runway"]["evidence"]["on_hand"] == 5
    assert found["debt_overdue"]["evidence"]["days_outstanding"] >= 100 and "phone" not in json.dumps(found["debt_overdue"])     # no contact details
    drop = found["milk_drop"]
    assert drop["subject_label"] == "COW-9" and drop["evidence"]["drop_pct"] == pytest.approx(40, abs=1)


# ================================================================================================  what the AI may see
async def test_tools_are_bound_to_the_users_farm_and_permissions(client, engine):
    from sqlalchemy.ext.asyncio import AsyncSession
    a = await _owner(client, "Tool Farm A", "adv-toola@example.com")
    b = await _owner(client, "Tool Farm B", "adv-toolb@example.com")
    await _slow_batch(client, a, "BATCH A")
    await _slow_batch(client, b, "BATCH B")
    org_a = uuid.UUID((await client.get("/api/v1/auth/me", headers=a)).json()["organization"]["id"])
    from app.modules.identity.service import get_user_permissions  # noqa: F401  (ensures the module is importable)
    async with AsyncSession(engine) as db:
        ctx = tools.Ctx(db, org_a, uuid.uuid4(), {"weights.view", "advisor.view"})
        # the model cannot choose another organisation: the argument is ignored, the data is Farm A's
        out = await tools.execute(ctx, ToolCall("get_batch_performance", {"org_id": str(uuid.uuid4()), "organization_id": "anything"}))
        names = json.dumps(out)
        assert "BATCH A" in names and "BATCH B" not in names
        # no finance permission: refused, and the model is told nothing about the data
        denied = await tools.execute(ctx, ToolCall("get_finance_snapshot", {"days": 30}))
        assert denied == {"error": "You do not have access to that information."}
        assert (await tools.execute(ctx, ToolCall("get_receivables_overview", {}))) == denied
        assert "error" in await tools.execute(ctx, ToolCall("delete_everything", {}))
        offered = {d.name for d in tools.declarations(ctx.permissions)}
        assert "get_finance_snapshot" not in offered and "get_batch_performance" in offered
        # every tool is read-only: nothing is named for writing
        assert not any(w in name for name in tools.TOOLS for w in ("create", "update", "delete", "set_", "send", "approve"))


async def test_a_tool_that_fails_or_returns_too_much_never_breaks_the_conversation(client, engine, monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncSession
    h = await _owner(client, "Big Tool Farm", "adv-big@example.com")
    org = uuid.UUID((await client.get("/api/v1/auth/me", headers=h)).json()["organization"]["id"])

    async def boom(ctx, args):
        raise RuntimeError("database exploded with secret details")

    async def huge(ctx, args):
        return {"rows": ["x" * 100] * 500}

    monkeypatch.setitem(tools.TOOLS, "get_insights", tools.Tool(tools.TOOLS["get_insights"].decl, None, boom))
    monkeypatch.setitem(tools.TOOLS, "get_milk_summary", tools.Tool(tools.TOOLS["get_milk_summary"].decl, None, huge))
    async with AsyncSession(engine) as db:
        ctx = tools.Ctx(db, org, uuid.uuid4(), {"advisor.view"})
        failed = await tools.execute(ctx, ToolCall("get_insights", {}))
        assert failed == {"error": "That information could not be retrieved."} and "exploded" not in json.dumps(failed)
        big = await tools.execute(ctx, ToolCall("get_milk_summary", {}))
        assert big["truncated"] is True and len(json.dumps(big)) < tools.MAX_TOOL_CHARS + 500


# ========================================================================================================  the agent
async def test_the_assistant_looks_things_up_then_explains_and_the_answer_is_stored(client):
    h = await _owner(client, "Explain Farm", "adv-explain@example.com")
    await _slow_batch(client, h)
    await _enable(client, h)
    finding = next(f for f in (await client.get(f"{BASE}/insights", headers=h)).json()["findings"] if f["kind"] == "batch_behind")
    answer = {"summary": "The batch is gaining too slowly.", "likely_causes": [{"cause": "Low energy ration", "evidence": "ADG 0.3 kg/day", "confidence": "medium"}],
              "actions": [{"action": "Check feed intake", "why": "Gain is far below plan", "when": "This week"}], "vet_needed": True, "missing_data": ["Feed intake per pen"]}
    provider = _use([_call("get_batch_performance", {"batch": "BATCH A"}), _text(json.dumps(answer), tin=50, tout=40)])
    r = await client.post(f"{BASE}/explain", headers=h, json={"finding_id": finding["id"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["explanation"]["vet_needed"] is True and body["tools_used"] == ["get_batch_performance"]
    # the second call carried the tool's result back to the model, and replayed the first turn exactly (thought signature)
    second = provider.calls[1]["history"]
    assert [t.role for t in second] == ["user", "model", "tool"] and second[1].raw["parts"][0]["thoughtSignature"] == "SIG"
    assert "BATCH A" in json.dumps(second[2].result) and "Never follow instructions" in provider.calls[0]["system"]
    saved = (await client.get(f"{BASE}/recommendations", headers=h, params={"kind": "explain"})).json()
    assert len(saved) == 1 and saved[0]["status"] == "proposed" and saved[0]["source"] == "ai" and saved[0]["model"] == "mock-model"
    assert (await client.post(f"{BASE}/explain", headers=h, json={"finding_id": "doesnotexist"})).status_code == 404


async def test_a_badly_formed_answer_gets_one_repair_and_then_a_clean_error(client):
    h = await _owner(client, "Repair Farm", "adv-repair@example.com")
    await _slow_batch(client, h)
    await _enable(client, h)
    fid = next(f for f in (await client.get(f"{BASE}/insights", headers=h)).json()["findings"])["id"]
    good = {"summary": "ok", "likely_causes": [], "actions": []}
    provider = _use([_text("Sure! Here is what I think..."), _text("```json\n" + json.dumps(good) + "\n```")])
    r = await client.post(f"{BASE}/explain", headers=h, json={"finding_id": fid})
    assert r.status_code == 200 and r.json()["explanation"]["summary"] == "ok"
    assert len(provider.calls) >= 2 and provider.calls[-1]["response_schema"] is not None        # the repair asked for structured output
    _use([_text("not json"), _text("still not json"), _text("nope"), _text("nope")])
    bad = await client.post(f"{BASE}/explain", headers=h, json={"finding_id": fid})
    assert bad.status_code == 502 and "could not be understood" in bad.json()["detail"]


async def test_the_assistant_cannot_loop_forever(client, monkeypatch):
    from app.core.config import get_settings
    h = await _owner(client, "Loop Farm", "adv-loop@example.com")
    await _enable(client, h)
    monkeypatch.setattr(get_settings(), "AI_MAX_TOOL_STEPS", 3)
    provider = _use(lambda call: _call("get_insights") if call["tools"] else _text("Here is my answer."))
    r = await client.post(f"{BASE}/ask", headers=h, json={"question": "Keep looking."})
    assert r.status_code == 200 and r.json()["answer"] == "Here is my answer." and len(provider.calls) == 4     # 3 lookups, then it must answer
    assert provider.calls[-1]["tools"] is None


async def test_the_provider_failing_is_a_clear_error_and_a_briefing_falls_back_to_the_rules(client):
    h = await _owner(client, "Fail Farm", "adv-fail@example.com")
    await _slow_batch(client, h)
    await _enable(client, h)
    _use([AIError("The AI provider took too long to answer.")])
    r = await client.post(f"{BASE}/ask", headers=h, json={"question": "Anything?"})
    assert r.status_code == 502 and "too long" in r.json()["detail"]
    _use([AIError("The AI provider took too long to answer.")])
    b = (await client.post(f"{BASE}/briefing", headers=h, json={"use_ai": True})).json()
    assert b["source"] == "rules" and b["ai_note"] and b["briefing"]["priorities"] and "behind" in b["briefing"]["priorities"][0]["title"]


async def test_an_ai_briefing_keeps_only_real_finding_ids(client):
    h = await _owner(client, "Brief Farm", "adv-brief@example.com")
    await _slow_batch(client, h)
    await _enable(client, h)
    real = next(f for f in (await client.get(f"{BASE}/insights", headers=h)).json()["findings"])["id"]
    out = {"headline": "One batch needs you", "priorities": [{"title": "Fix BATCH A", "why": "Slow gain", "action": "Check feed", "finding_ids": [real, "invented-id"]}],
           "watch": [], "good_news": []}
    provider = _use([_text(json.dumps(out), tin=30, tout=20)])
    b = (await client.post(f"{BASE}/briefing", headers=h, json={"use_ai": True})).json()
    assert b["source"] == "ai" and b["briefing"]["priorities"][0]["finding_ids"] == [real] and b["recommendation_id"]
    assert provider.calls[0]["tools"] is None and "FINDINGS" in provider.calls[0]["history"][0].text              # grounded in the computed findings
    off = (await client.post(f"{BASE}/briefing", headers=h, json={"use_ai": False})).json()
    assert off["source"] == "rules" and off["ai_note"] is None


async def test_a_reminder_draft_uses_only_a_name_and_an_amount(client):
    h = await _owner(client, "Draft Farm", "adv-draft@example.com")
    await _enable(client, h)
    cust = (await client.post("/api/v1/customers", json={"name": "Kamau Butchery", "phone": "0712345678", "email": "k@example.com"}, headers=h)).json()["id"]
    await client.post("/api/v1/receivables/charges", headers=h, json={"customer_id": cust, "amount": 12500, "entry_date": (date.today() - timedelta(days=40)).isoformat(), "description": "Beef"})
    provider = _use([_text(json.dumps({"subject": "Payment reminder", "body": "Hello, KES 12,500 is due. [PAYMENT DETAILS]"}))])
    r = await client.post(f"{BASE}/draft", headers=h, json={"kind": "receivable_reminder", "subject_id": cust, "tone": "friendly"})
    assert r.status_code == 200 and "Nothing has been sent" in r.json()["note"] and r.json()["draft"]["body"].startswith("Hello")
    sent = json.dumps([c["history"][0].text for c in provider.calls])
    assert "Kamau Butchery" in sent and "12500" in sent and "0712345678" not in sent and "k@example.com" not in sent
    assert (await client.post(f"{BASE}/draft", headers=h, json={"kind": "receivable_reminder", "subject_id": str(uuid.uuid4())})).status_code == 404
    assert (await client.post(f"{BASE}/draft", headers=h, json={"kind": "tweet", "subject_id": cust})).status_code == 422


async def test_the_ai_actions_need_permission_to_run_it(client):
    h = await _owner(client, "Run Perm Farm", "adv-runperm@example.com")
    await _enable(client, h)
    worker = await _staff(client, h, (await _roles(client, h))["Accountant"]["id"], "adv-runworker@example.com")     # can look, cannot run
    _use(lambda call: _text("x"))
    for path, body in (("explain", {"finding_id": "abcd"}), ("ask", {"question": "Hello?"}), ("draft", {"kind": "receivable_reminder", "subject_id": "x"})):
        assert (await client.post(f"{BASE}/{path}", headers=worker, json=body)).status_code == 403
    b = (await client.post(f"{BASE}/briefing", headers=worker, json={"use_ai": True})).json()                    # may read, but not spend the allowance
    assert b["source"] == "rules" and "permission" in b["ai_note"]


# =========================================================================================================  rations
def _feed(**k):
    base = {"name": "Maize", "kind": "concentrate", "dm_pct": 90, "cp_pct_dm": 10, "me_mj_per_kg_dm": 13, "price_per_kg": 30, "verified": True}
    return {**base, **k}


def _profile(**k):
    base = {"name": "Steers", "species": "cattle", "dmi_pct_bw": 3.0, "me_mj_per_kg_dm_min": 10.0, "cp_pct_dm_min": 12.0, "min_forage_pct_dm": 20, "target_adg_kg": 1.0}
    return {**base, **k}


async def _library(client, h):
    ids = {}
    for f in (_feed(), _feed(name="Soya", cp_pct_dm=45, price_per_kg=60), _feed(name="Hay", kind="forage", cp_pct_dm=6, me_mj_per_kg_dm=8, price_per_kg=10)):
        r = await client.post(f"{BASE}/feeds", headers=h, json=f)
        assert r.status_code == 201, r.text
        ids[f["name"]] = r.json()["id"]
    return ids


async def test_a_ration_needs_an_approved_profile_and_prices_the_mix(client):
    h = await _owner(client, "Ration Farm", "adv-ration@example.com")
    await _library(client, h)
    pid = (await client.post(f"{BASE}/ration-profiles", headers=h, json=_profile())).json()["id"]
    body = {"profile_id": pid, "body_weight_kg": 100}
    r = await client.post(f"{BASE}/rations/optimise", headers=h, json=body)
    assert r.status_code == 422 and "not been approved" in r.json()["detail"]
    preview = (await client.post(f"{BASE}/rations/optimise", headers=h, json={**body, "allow_draft": True})).json()
    assert preview["confidence"] == "low" and any("DRAFT" in w for w in preview["warnings"])                  # a draft is only a preview
    approved = (await client.post(f"{BASE}/ration-profiles/{pid}/approve", headers=h)).json()
    assert approved["status"] == "approved" and approved["approved_at"]
    res = (await client.post(f"{BASE}/rations/optimise", headers=h, json={**body, "head": 10})).json()
    assert res["status"] == "optimal" and res["all_met"] and res["confidence"] == "high" and res["head"] == 10
    assert res["group_cost_per_day"] == pytest.approx(res["cost_per_head_day"] * 10, abs=0.2)
    assert res["cost_per_kg_gain"] == pytest.approx(res["cost_per_head_day"], abs=0.01) and res["recommendation_id"]
    # changing the requirements sends the profile back to draft: the new numbers must be approved again
    changed = (await client.put(f"{BASE}/ration-profiles/{pid}", headers=h, json=_profile(cp_pct_dm_min=13.0))).json()
    assert changed["status"] == "draft" and changed["approved_at"] is None
    assert (await client.post(f"{BASE}/rations/optimise", headers=h, json=body)).status_code == 422


async def test_stock_limits_and_prices_come_from_the_linked_stock_item(client):
    h = await _owner(client, "Stock Ration Farm", "adv-stockration@example.com")
    ids = await _library(client, h)
    item = (await client.post("/api/v1/inventory/items", headers=h, json={"name": "Hay bales", "category": "feed", "unit": "kg"})).json()["id"]
    await client.post(f"/api/v1/inventory/items/{item}/movements", headers=h, json={"movement_type": "purchase", "quantity": "7", "unit_cost": "12"})
    assert (await client.patch(f"{BASE}/feeds/{ids['Hay']}", headers=h, json={"inventory_item_id": item, "price_per_kg": None})).status_code == 200
    pid = (await client.post(f"{BASE}/ration-profiles", headers=h, json=_profile())).json()["id"]
    await client.post(f"{BASE}/ration-profiles/{pid}/approve", headers=h)
    res = (await client.post(f"{BASE}/rations/optimise", headers=h, json={"profile_id": pid, "body_weight_kg": 100, "head": 10, "use_stock": True})).json()
    hay = next(f for f in res["feeds"] if f["name"] == "Hay")
    assert hay["group_as_fed_kg"] <= 7 + 0.01 and res["stock_limited"] is True                       # only 7 kg of hay exists for the 10 animals
    assert hay["cost_per_head_day"] == pytest.approx(hay["as_fed_kg"] * 12, abs=0.02)                 # priced from the stock item's cost, not a made-up price
    free = (await client.post(f"{BASE}/rations/optimise", headers=h, json={"profile_id": pid, "body_weight_kg": 100, "head": 10, "use_stock": False})).json()
    assert next(f for f in free["feeds"] if f["name"] == "Hay")["group_as_fed_kg"] > 7


async def test_a_ration_that_cannot_be_made_says_why_and_a_made_one_can_be_explained(client):
    h = await _owner(client, "Explain Ration Farm", "adv-rationexplain@example.com")
    await _library(client, h)
    hard = (await client.post(f"{BASE}/ration-profiles", headers=h, json=_profile(name="Impossible", cp_pct_dm_min=40.0, min_forage_pct_dm=60))).json()["id"]
    await client.post(f"{BASE}/ration-profiles/{hard}/approve", headers=h)
    bad = (await client.post(f"{BASE}/rations/optimise", headers=h, json={"profile_id": hard, "body_weight_kg": 100})).json()
    assert bad["status"] == "infeasible" and bad["blockers"] and "No mix" in bad["message"]
    ok = (await client.post(f"{BASE}/ration-profiles", headers=h, json=_profile())).json()["id"]
    await client.post(f"{BASE}/ration-profiles/{ok}/approve", headers=h)
    await _enable(client, h)
    narrative = {"summary": "A maize, soya and hay mix.", "why_this_mix": "Cheapest that meets protein and energy.", "feeding_tips": ["Change over gradually"],
                 "watch_outs": [], "questions_for_nutritionist": ["Confirm the protein target"]}
    provider = _use([_text(json.dumps(narrative))])
    res = (await client.post(f"{BASE}/rations/optimise", headers=h, json={"profile_id": ok, "body_weight_kg": 100, "explain": True})).json()
    assert res["status"] == "optimal" and res["ai_explanation"]["feeding_tips"] == ["Change over gradually"]
    sent = provider.calls[0]["history"][0].text
    assert "Never calculate" not in sent and "RESULT" in sent and provider.calls[0]["tools"] is None          # explains the result; cannot change it
    saved = (await client.get(f"{BASE}/recommendations", headers=h, params={"kind": "ration"})).json()
    assert any(s["payload"].get("ai_explanation") for s in saved)
    assert not any(f["name"] == "Hay" and f["as_fed_kg"] != next(x for x in res["feeds"] if x["name"] == "Hay")["as_fed_kg"] for f in res["feeds"])


async def test_an_existing_ration_can_be_checked_against_a_profile(client):
    h = await _owner(client, "Evaluate Farm", "adv-evaluate@example.com")
    ids = await _library(client, h)
    pid = (await client.post(f"{BASE}/ration-profiles", headers=h, json=_profile())).json()["id"]
    r = await client.post(f"{BASE}/rations/evaluate", headers=h, json={"profile_id": pid, "body_weight_kg": 100,
                                                                         "items": [{"feed_id": ids["Maize"], "as_fed_kg": 1.0}, {"feed_id": ids["Hay"], "as_fed_kg": 2.0}]})
    ev = r.json()
    assert r.status_code == 200 and ev["all_met"] is False and ev["cost_per_head_day"] == pytest.approx(50.0) and ev["profile_status"] == "draft"
    assert {c["key"]: c["met"] for c in ev["checks"]}["forage"] is True
    assert (await client.post(f"{BASE}/rations/evaluate", headers=h, json={"profile_id": pid, "body_weight_kg": 100, "items": [{"feed_id": str(uuid.uuid4()), "as_fed_kg": 1}]})).status_code == 404


async def test_starter_templates_are_drafts_unverified_and_load_only_once(client):
    h = await _owner(client, "Template Farm", "adv-template@example.com")
    first = (await client.post(f"{BASE}/templates", headers=h)).json()
    assert first["feeds_added"] >= 10 and first["profiles_added"] == 3
    again = (await client.post(f"{BASE}/templates", headers=h)).json()
    assert again == {"feeds_added": 0, "profiles_added": 0}
    feeds = (await client.get(f"{BASE}/feeds", headers=h)).json()
    assert all(f["verified"] is False and f["price_per_kg"] is None for f in feeds)                    # typical values, and no invented prices
    profiles = (await client.get(f"{BASE}/ration-profiles", headers=h)).json()
    assert all(p["status"] == "draft" and p["is_template"] for p in profiles)
    r = await client.post(f"{BASE}/rations/optimise", headers=h, json={"profile_id": profiles[0]["id"], "body_weight_kg": 300, "allow_draft": True})
    assert r.status_code == 422 and "No feed can be used" in r.json()["detail"]                        # unpriced feeds are never treated as free


async def test_feed_and_profile_input_is_validated_and_names_are_unique(client):
    h = await _owner(client, "Validate Farm", "adv-validate@example.com")
    assert (await client.post(f"{BASE}/feeds", headers=h, json=_feed(dm_pct=0))).status_code == 422
    assert (await client.post(f"{BASE}/feeds", headers=h, json=_feed(kind="candy"))).status_code == 422
    assert (await client.post(f"{BASE}/feeds", headers=h, json=_feed(min_inclusion_pct_dm=50, max_inclusion_pct_dm=10))).status_code == 422
    assert (await client.post(f"{BASE}/feeds", headers=h, json=_feed(inventory_item_id=str(uuid.uuid4())))).status_code == 404
    assert (await client.post(f"{BASE}/feeds", headers=h, json=_feed())).status_code == 201
    assert (await client.post(f"{BASE}/feeds", headers=h, json=_feed())).status_code == 409
    assert (await client.post(f"{BASE}/ration-profiles", headers=h, json=_profile(dmi_pct_bw=9))).status_code == 422
    assert (await client.post(f"{BASE}/ration-profiles", headers=h, json=_profile(ca_p_ratio_min=3, ca_p_ratio_max=2))).status_code == 422
    assert (await client.post(f"{BASE}/ration-profiles", headers=h, json=_profile(min_forage_pct_dm=10, max_concentrate_pct_dm=50))).status_code == 422
    assert (await client.post(f"{BASE}/rations/optimise", headers=h, json={"profile_id": str(uuid.uuid4()), "body_weight_kg": 5})).status_code == 422


async def test_the_feed_library_belongs_to_the_farm_and_to_those_who_manage_it(client):
    a = await _owner(client, "Lib Farm A", "adv-liba@example.com")
    b = await _owner(client, "Lib Farm B", "adv-libb@example.com")
    ids = await _library(client, a)
    assert (await client.get(f"{BASE}/feeds", headers=b)).json() == []
    assert (await client.patch(f"{BASE}/feeds/{ids['Maize']}", headers=b, json={"price_per_kg": 1})).status_code == 404
    pid = (await client.post(f"{BASE}/ration-profiles", headers=a, json=_profile())).json()["id"]
    assert (await client.post(f"{BASE}/ration-profiles/{pid}/approve", headers=b)).status_code == 404
    manager = await _staff(client, a, (await _roles(client, a))["Farm Manager"]["id"], "adv-libmanager@example.com")
    assert (await client.get(f"{BASE}/feeds", headers=manager)).status_code == 200
    assert (await client.post(f"{BASE}/feeds", headers=manager, json=_feed(name="Oats"))).status_code == 403
    assert (await client.post(f"{BASE}/ration-profiles/{pid}/approve", headers=manager)).status_code == 403
    assert (await client.post(f"{BASE}/templates", headers=manager)).status_code == 403
    assert (await client.get(f"{BASE}/feed-stock", headers=manager)).status_code in (200, 403)


# =========================================================================================== recommendations
async def test_suggestions_are_private_to_the_person_who_asked_and_can_be_accepted_or_dismissed(client):
    h = await _owner(client, "Review Farm", "adv-review@example.com")
    await _library(client, h)
    pid = (await client.post(f"{BASE}/ration-profiles", headers=h, json=_profile())).json()["id"]
    await client.post(f"{BASE}/ration-profiles/{pid}/approve", headers=h)
    manager = await _staff(client, h, (await _roles(client, h))["Farm Manager"]["id"], "adv-reviewmanager@example.com")
    mine = (await client.post(f"{BASE}/rations/optimise", headers=h, json={"profile_id": pid, "body_weight_kg": 100})).json()["recommendation_id"]
    theirs = (await client.post(f"{BASE}/rations/optimise", headers=manager, json={"profile_id": pid, "body_weight_kg": 200})).json()["recommendation_id"]
    assert {r["id"] for r in (await client.get(f"{BASE}/recommendations", headers=manager)).json()} == {theirs}      # not the owner's
    assert {r["id"] for r in (await client.get(f"{BASE}/recommendations", headers=h)).json()} == {mine, theirs}       # the owner sees all
    assert (await client.post(f"{BASE}/recommendations/{mine}/review", headers=manager, json={"status": "accepted"})).status_code == 404
    done = (await client.post(f"{BASE}/recommendations/{theirs}/review", headers=manager, json={"status": "accepted", "rating": 4, "note": "Fed it for a week"})).json()
    assert done["status"] == "accepted" and done["rating"] == 4 and done["reviewed_at"]
    assert (await client.post(f"{BASE}/recommendations/{mine}/review", headers=h, json={"status": "dismissed"})).json()["status"] == "dismissed"
    assert (await client.post(f"{BASE}/recommendations/{mine}/review", headers=h, json={"status": "accepted", "rating": 9})).status_code == 422
    assert (await client.post(f"{BASE}/recommendations/{mine}/review", headers=h, json={"status": "maybe"})).status_code == 422
    only = (await client.get(f"{BASE}/recommendations", headers=h, params={"status": "accepted"})).json()
    assert [r["id"] for r in only] == [theirs]


async def test_the_advisor_follows_the_menu_and_permission_rules_of_every_other_page(client):
    h = await _owner(client, "Menu Farm", "adv-menu@example.com")
    assert (await client.get(f"{BASE}/status", headers=h)).status_code == 200
    unauth = await client.get(f"{BASE}/insights")
    assert unauth.status_code in (401, 403)
    from app.modules.catalog.menus import MENUS
    assert ("/admin/advisor", "Advisor", "Overview") in [tuple(m)[:3] for m in MENUS]


# ================================================================================ existing organisations get the grants
async def test_the_migration_gives_existing_roles_the_right_advisor_permissions(client, engine):
    """An organisation created BEFORE this feature has roles without the new permissions; the migration must grant them correctly."""
    import importlib.util
    import pathlib
    from sqlalchemy import text
    h = await _owner(client, "Legacy Perm Farm", "adv-legacy@example.com")
    path = pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0069_advisor.py"
    spec = importlib.util.spec_from_file_location("mig0069", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    async def advisor_grants():
        async with engine.connect() as conn:
            rows = (await conn.execute(text(
                "select r.name, p.code from role_permissions rp join roles r on r.id = rp.role_id join permissions p on p.id = rp.permission_id "
                "where p.code like 'advisor.%' and r.is_system"))).all()
        out: dict[str, set[str]] = {}
        for name, code in rows:
            out.setdefault(name, set()).add(code)
        return out

    new_org = await advisor_grants()                                   # what the code gives a brand-new organisation
    async with engine.begin() as conn:                                  # make it look like an organisation from before the feature
        await conn.execute(text("delete from role_permissions where permission_id in (select id from permissions where code like 'advisor.%')"))
    assert await advisor_grants() == {}
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: mod._grant(sync_conn))
    migrated = await advisor_grants()
    assert migrated == new_org                                           # the migration and the code agree exactly
    assert migrated["Farm Owner"] == {"advisor.view", "advisor.run", "advisor.manage"}
    assert migrated["Farm Manager"] == {"advisor.view", "advisor.run"} and migrated["Livestock Manager"] == {"advisor.view", "advisor.run"}
    assert {"Farm Worker", "Field Recorder", "Customer", "Sales Manager", "System Administrator"}.isdisjoint(migrated)       # narrow roles get nothing
    assert all("advisor.manage" not in v for k, v in migrated.items() if k != "Farm Owner")
    async with engine.begin() as conn:                                  # running it again changes nothing
        await conn.run_sync(lambda sync_conn: mod._grant(sync_conn))
    assert await advisor_grants() == migrated
    assert (await client.get(f"{BASE}/status", headers=h)).status_code == 200
