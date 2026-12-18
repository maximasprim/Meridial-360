"""What the AI assistant may look at: a small set of READ-ONLY tools over the farm's own data.

The assistant never touches the database. It asks for one of these tools by name; the server runs it, bound to the signed-in
person's organisation and permissions, and hands back trimmed results. So:

  * the organisation is fixed by the server, never by an argument the model supplies;
  * a tool needs the same permission the same data needs anywhere else in the app (a farm worker's assistant cannot read
    finance), and a refused tool tells the model only that access is not allowed;
  * results are small, contain no phone numbers or e-mail addresses, and nothing here can change a record.
"""
from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Awaitable, Callable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.advisor import insights
from app.modules.advisor.providers import ToolCall, ToolDecl

logger = logging.getLogger("advisor.tools")
MAX_TOOL_CHARS = 12_000


@dataclass
class Ctx:
    db: AsyncSession
    org_id: uuid.UUID
    user_id: uuid.UUID
    permissions: set[str]


@dataclass
class Tool:
    decl: ToolDecl
    permission: str | None
    handler: Callable[[Ctx, dict], Awaitable[Any]]


def _obj(props: dict[str, Any] | None = None, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props or {}, **({"required": required} if required else {})}


def _jsonable(x: Any) -> Any:
    return json.loads(json.dumps(x, default=lambda o: float(o) if isinstance(o, Decimal) else (o.isoformat() if hasattr(o, "isoformat") else str(o))))


# -------------------------------------------------------------------------------------------------- handlers
async def _get_insights(ctx: Ctx, args: dict) -> Any:
    areas = [a for a in (args.get("areas") or []) if a in insights.AREA_PERMISSION] or None
    found = await insights.run_all(ctx.db, ctx.org_id, ctx.permissions, areas)
    return {"count": len(found), "findings": [{k: f[k] for k in ("id", "kind", "area", "severity", "title", "detail", "evidence", "actions")} for f in found[:30]]}


async def _batch_performance(ctx: Ctx, args: dict) -> Any:
    from app.modules.weights import service as weights
    data = await weights.overview(ctx.db, ctx.org_id)
    batches = data["batches"]
    wanted = (args.get("batch") or "").strip().lower()
    if wanted:
        batches = [b for b in batches if wanted in (b.get("batch") or "").lower()]
    return {"as_of": data["as_of"], "thresholds": data["thresholds"], "batches": batches[:20]}


async def _animal_performance(ctx: Ctx, args: dict) -> Any:
    from app.modules.weights import service as weights
    tag = str(args.get("tag") or "").strip().lower()
    if not tag:
        return {"error": "Give the animal's tag number."}
    rows = (await weights.overview(ctx.db, ctx.org_id))["animals"]
    row = next((r for r in rows if str(r.get("tag", "")).lower() == tag), None)
    if row is None:
        return {"error": f"No animal with tag {args.get('tag')} was found."}
    keep = ("tag", "species", "breed", "batch", "current_kg", "last_weighed", "days_since_weighed", "overall_adg", "recent_adg", "adg", "adg_band",
            "target_kg", "remaining_kg", "est_ready_date", "days_to_ready", "stage", "schedule", "days_late", "required_adg", "plan_adg",
            "deadline", "health_status", "hold_reason", "progress_pct")
    return {k: row.get(k) for k in keep if k in row}


async def _feed_stock(ctx: Ctx, args: dict) -> Any:
    from app.modules.advisor import service
    return {"feeds": await service.feed_stock_overview(ctx.db, ctx.org_id)}


async def _list_profiles(ctx: Ctx, args: dict) -> Any:
    from app.modules.advisor.models import RationProfile
    rows = (await ctx.db.execute(select(RationProfile).where(RationProfile.organization_id == ctx.org_id, RationProfile.status == "approved")
                                 .order_by(RationProfile.name))).scalars().all()
    return {"profiles": [{"id": str(p.id), "name": p.name, "species": p.species, "target_adg_kg": p.target_adg_kg, "target_milk_l": p.target_milk_l,
                          "body_weight_min_kg": p.body_weight_min_kg, "body_weight_max_kg": p.body_weight_max_kg} for p in rows]}


async def _run_optimiser(ctx: Ctx, args: dict) -> Any:
    from app.modules.advisor import service
    try:
        weight = float(args.get("body_weight_kg"))
        head = int(args.get("head") or 1)
    except (TypeError, ValueError):
        return {"error": "body_weight_kg must be a number."}
    return await service.optimise_for_org(ctx.db, ctx.org_id, ctx.user_id, str(args.get("profile") or ""), weight, head, None, True, allow_draft=False, save=False)


async def _finance_snapshot(ctx: Ctx, args: dict) -> Any:
    from app.modules.finance.service import get_summary
    days = min(max(int(args.get("days") or 30), 1), 365)
    end = date.today()
    s = await get_summary(ctx.db, ctx.org_id, end - timedelta(days=days - 1), end)
    top = lambda d: sorted(((k, float(v)) for k, v in d.items()), key=lambda kv: -kv[1])[:6]
    return {"days": days, "income": float(s.total_income), "expense": float(s.total_expense), "net": float(s.net_income),
            "top_income_categories": top(s.income_by_category), "top_expense_categories": top(s.expense_by_category), "currency": "KES"}


async def _receivables(ctx: Ctx, args: dict) -> Any:
    from app.modules.receivables.service import balances
    b = await balances(ctx.db, ctx.org_id)
    return {"total_outstanding": b["total_outstanding"], "customers_owing": b["customers_owing"], "ageing": b["ageing"],
            "top_customers": [{"name": c["customer_name"], "balance": c["balance"], "days_outstanding": c["days_outstanding"]} for c in b["customers"][:10]]}


async def _milk_summary(ctx: Ctx, args: dict) -> Any:
    from app.modules.dairy.models import MilkProductionRecord
    from app.modules.livestock.models import Animal
    since = date.today() - timedelta(days=14)
    rows = (await ctx.db.execute(select(MilkProductionRecord.production_date, MilkProductionRecord.animal_id, func.sum(MilkProductionRecord.quantity_liters)).where(
        MilkProductionRecord.organization_id == ctx.org_id, MilkProductionRecord.production_date > since)
        .group_by(MilkProductionRecord.production_date, MilkProductionRecord.animal_id))).all()
    per_day: dict[date, float] = {}
    per_animal: dict[uuid.UUID, list[float]] = {}
    for d, a, q in rows:
        per_day[d] = per_day.get(d, 0.0) + float(q)
        per_animal.setdefault(a, []).append(float(q))
    tags = {a.id: a.animal_number for a in (await ctx.db.execute(select(Animal).where(Animal.id.in_(list(per_animal) or [uuid.uuid4()])))).scalars()}
    avg = sorted(((tags.get(a, "?"), round(sum(v) / len(v), 2)) for a, v in per_animal.items()), key=lambda kv: -kv[1])
    wanted = str(args.get("tag") or "").lower()
    if wanted:
        avg = [x for x in avg if x[0].lower() == wanted]
    return {"herd_litres_per_day": [{"date": d.isoformat(), "litres": round(v, 1)} for d, v in sorted(per_day.items())],
            "avg_litres_per_day_by_animal": [{"tag": t, "avg_l_day": v} for t, v in avg[:15]]}


TOOLS: dict[str, Tool] = {t.decl.name: t for t in [
    Tool(ToolDecl("get_insights", "List what currently needs attention on the farm (behind-schedule batches, stalled animals, milk drops, low feed stock, expense spikes, overdue debts), with evidence. Start here.",
                  _obj({"areas": {"type": "array", "items": {"type": "string", "enum": list(insights.AREA_PERMISSION)}, "description": "Limit to these areas"}})),
         "advisor.view", _get_insights),
    Tool(ToolDecl("get_batch_performance", "Performance of animal batches: head, average daily gain (ADG), progress to target weight, how many are behind schedule.",
                  _obj({"batch": {"type": "string", "description": "Part of a batch name; omit for all batches"}})), "weights.view", _batch_performance),
    Tool(ToolDecl("get_animal_performance", "Weight performance of ONE animal by tag number: current weight, ADG, target, schedule, health status.",
                  _obj({"tag": {"type": "string"}}, ["tag"])), "weights.view", _animal_performance),
    Tool(ToolDecl("get_feed_stock_and_prices", "Feeds in stock with quantity on hand, recent daily use, unit cost and days of cover.", _obj()), "inventory.read", _feed_stock),
    Tool(ToolDecl("list_ration_profiles", "The approved ration profiles (what each class of animal needs) that the ration optimiser can use.", _obj()), "advisor.view", _list_profiles),
    Tool(ToolDecl("run_ration_optimizer", "Compute the cheapest ration that meets an approved profile for a body weight, from the feeds in the feed library and in stock. The only source of ration numbers.",
                  _obj({"profile": {"type": "string", "description": "Profile name or id"}, "body_weight_kg": {"type": "number"}, "head": {"type": "integer"}},
                       ["profile", "body_weight_kg"])), "advisor.view", _run_optimiser),
    Tool(ToolDecl("get_finance_snapshot", "Income, expense and net profit for the last N days, with the biggest categories.",
                  _obj({"days": {"type": "integer", "description": "1 to 365, default 30"}})), "finance.read", _finance_snapshot),
    Tool(ToolDecl("get_receivables_overview", "What customers owe: total, ageing and the biggest debtors (names and amounts only).", _obj()), "finance.read", _receivables),
    Tool(ToolDecl("get_milk_summary", "Milk produced per day for the herd over the last 14 days and each cow's average litres per day.",
                  _obj({"tag": {"type": "string", "description": "One cow's tag; omit for the herd"}})), "dairy.read", _milk_summary),
]}


def declarations(permissions: set[str]) -> list[ToolDecl]:
    """Only the tools this person's permissions allow are even offered to the model."""
    return [t.decl for t in TOOLS.values() if t.permission is None or t.permission in permissions]


async def execute(ctx: Ctx, call: ToolCall) -> dict[str, Any]:
    """Run one requested tool. Never raises: whatever goes wrong the model gets a short, safe error."""
    tool = TOOLS.get(call.name)
    if tool is None:
        return {"error": f"Unknown tool {call.name}."}
    if tool.permission and tool.permission not in ctx.permissions:
        return {"error": "You do not have access to that information."}
    try:
        data = _jsonable(await tool.handler(ctx, call.args if isinstance(call.args, dict) else {}))
    except Exception:  # noqa: BLE001 - a failing tool must not break the conversation
        logger.exception("tool %s failed", call.name)
        return {"error": "That information could not be retrieved."}
    text = json.dumps(data)
    if len(text) > MAX_TOOL_CHARS:
        return {"truncated": True, "note": "Result was too large; ask for something narrower.", "preview": text[:MAX_TOOL_CHARS]}
    return data if isinstance(data, dict) else {"result": data}
