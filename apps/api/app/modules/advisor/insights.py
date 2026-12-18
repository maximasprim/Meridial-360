"""Rule-based insights: what deserves attention on the farm right now, with the evidence. No AI is involved here.

Each detector reads data the system already keeps and returns findings. The AI assistant (when it is switched on) can explain,
prioritise and draft actions for these findings, but they exist and are useful without it.

Every finding belongs to an AREA (weights, dairy, inventory, finance, receivables) and a user only receives findings for the
areas their own permissions allow, so the Advisor can never show someone data they could not open elsewhere.
"""
from __future__ import annotations

import hashlib
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

AREA_PERMISSION = {"weights": "weights.view", "dairy": "dairy.read", "inventory": "inventory.read",
                   "finance": "finance.read", "receivables": "finance.read"}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}

STALE_WEIGH_DAYS = 45            # an animal not weighed for this long
MILK_DROP_PCT = 20.0             # recent daily yield this far below the animal's own baseline
MILK_MIN_BASELINE_L = 3.0
FEED_COVER_DAYS = 7              # feed stock that will not last this long at the current rate
EXPENSE_SPIKE_RATIO = 1.4
EXPENSE_SPIKE_MIN = 10_000
DEBT_OVERDUE_DAYS = 60


def finding(kind: str, area: str, severity: str, title: str, detail: str, subject_type: str, subject_id: str | None,
            subject_label: str, evidence: dict[str, Any], actions: list[str]) -> dict[str, Any]:
    fid = hashlib.sha1(f"{kind}|{subject_type}|{subject_id or subject_label}".encode()).hexdigest()[:16]
    return {"id": fid, "kind": kind, "area": area, "severity": severity, "title": title, "detail": detail,
            "subject_type": subject_type, "subject_id": subject_id, "subject_label": subject_label,
            "evidence": evidence, "actions": actions}


def _f(x) -> float | None:
    return None if x is None else float(x)


# ------------------------------------------------------------------------------------------------------ weights
async def weights_findings(db: AsyncSession, org_id: uuid.UUID) -> list[dict]:
    from app.modules.weights import service as weights

    data = await weights.overview(db, org_id)
    rows = data["animals"]
    out: list[dict] = []
    by_batch: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_batch[r.get("batch") or "No batch"].append(r)

    for batch, items in by_batch.items():
        head = len(items)
        late = [r for r in items if r.get("schedule") in ("behind", "overdue")]
        if late:
            worst = max((r.get("days_late") or 0) for r in late)
            adgs = [r["adg"] for r in items if r.get("adg") is not None]
            share = len(late) / head
            severity = "high" if share >= 0.3 or len(late) >= 5 or worst >= 21 else "medium"
            slowest = sorted(late, key=lambda r: -(r.get("days_late") or 0))[:5]
            out.append(finding(
                "batch_behind", "weights", severity, f"{batch}: {len(late)} of {head} animals are behind schedule",
                f"They are expected to reach target up to {worst} days late. Average daily gain across the batch is "
                f"{(sum(adgs) / len(adgs)):.2f} kg/day." if adgs else f"They are expected to reach target up to {worst} days late.",
                "batch", None, batch,
                {"head": head, "behind": len(late), "worst_days_late": worst,
                 "avg_adg_kg_day": round(sum(adgs) / len(adgs), 3) if adgs else None,
                 "slowest": [{"tag": r["tag"], "adg": r.get("adg"), "required_adg": r.get("required_adg"), "days_late": r.get("days_late")} for r in slowest]},
                ["Check what the batch is actually being fed against the ration plan, and feed intake and refusals.",
                 "Re-weigh the slowest animals to confirm the figures.", "Look for health problems, worms or lameness in the slowest animals.",
                 "Consider sorting the slowest animals into a group with a higher-energy ration."]))

        stalled = [r for r in items if r.get("stage") == "stalled"]
        if stalled:
            out.append(finding(
                "gain_stalled", "weights", "high", f"{batch}: {len(stalled)} animal{'s have' if len(stalled) != 1 else ' has'} stopped gaining weight",
                "Recent weight gain is flat or negative, which usually means illness, a feed problem, or a weighing error.",
                "batch", None, batch, {"animals": [{"tag": r["tag"], "recent_adg": r.get("recent_adg"), "current_kg": r.get("current_kg")} for r in stalled[:10]],
                                       "count": len(stalled)},
                ["Have the animals checked for illness (a vet should diagnose and treat).", "Re-weigh to rule out a recording error.",
                 "Check they are getting to the feed and water."]))

        overdue = [r for r in items if (r.get("days_since_weighed") or 0) > STALE_WEIGH_DAYS and r.get("target_kg")]
        if overdue:
            out.append(finding(
                "weigh_overdue", "weights", "low", f"{batch}: {len(overdue)} animal{'s have' if len(overdue) != 1 else ' has'} not been weighed for over {STALE_WEIGH_DAYS} days",
                "Without recent weights the system cannot tell whether they are on track.", "batch", None, batch,
                {"count": len(overdue), "longest_days": max(r["days_since_weighed"] for r in overdue), "tags": [r["tag"] for r in overdue[:15]]},
                ["Schedule a weigh day for these animals."]))

        ready = [r for r in items if r.get("stage") == "ready" and not r.get("hold_reason")]
        held = [r for r in items if r.get("stage") == "ready" and r.get("hold_reason")]
        if ready:
            out.append(finding(
                "ready_to_sell", "weights", "info", f"{batch}: {len(ready)} animal{'s are' if len(ready) != 1 else ' is'} at target weight",
                "Holding animals past target costs feed without adding value.", "batch", None, batch,
                {"count": len(ready), "tags": [r["tag"] for r in ready[:20]], "avg_kg": round(sum(r["current_kg"] for r in ready if r.get("current_kg")) / max(1, sum(1 for r in ready if r.get("current_kg"))), 1)},
                ["Plan the sale or move them to the next stage."]))
        if held:
            out.append(finding(
                "ready_but_held", "weights", "medium", f"{batch}: {len(held)} animal{'s are' if len(held) != 1 else ' is'} at target but on hold",
                "They have reached target weight but cannot be sold yet.", "batch", None, batch,
                {"count": len(held), "holds": [{"tag": r["tag"], "reason": r.get("hold_reason")} for r in held[:10]]},
                ["Resolve the hold (for example finish the treatment or withdrawal period) so they can be sold."]))
    return out


# --------------------------------------------------------------------------------------------------------- dairy
async def dairy_findings(db: AsyncSession, org_id: uuid.UUID, today: date | None = None) -> list[dict]:
    from app.modules.dairy.models import MilkProductionRecord
    from app.modules.livestock.models import Animal

    today = today or date.today()
    start = today - timedelta(days=21)
    recs = (await db.execute(select(MilkProductionRecord).where(
        MilkProductionRecord.organization_id == org_id, MilkProductionRecord.production_date > start,
        MilkProductionRecord.production_date <= today))).scalars().all()
    by_animal: dict[uuid.UUID, list] = defaultdict(list)
    for r in recs:
        by_animal[r.animal_id].append(r)
    if not by_animal:
        return []
    tags = {a.id: a.animal_number for a in (await db.execute(select(Animal).where(Animal.id.in_(list(by_animal))))).scalars()}
    out: list[dict] = []
    for animal_id, items in by_animal.items():
        daily: dict[date, float] = defaultdict(float)
        for r in items:
            daily[r.production_date] += float(r.quantity_liters)
        recent_days = [d for d in daily if d > today - timedelta(days=7)]
        base_days = [d for d in daily if today - timedelta(days=21) < d <= today - timedelta(days=7)]
        tag = tags.get(animal_id, "?")
        if len(recent_days) >= 5 and len(base_days) >= 7:
            recent = sum(daily[d] for d in recent_days) / len(recent_days)
            base = sum(daily[d] for d in base_days) / len(base_days)
            drop = (base - recent) / base * 100 if base > 0 else 0
            if base >= MILK_MIN_BASELINE_L and drop >= MILK_DROP_PCT:
                out.append(finding(
                    "milk_drop", "dairy", "high" if drop >= 35 else "medium", f"{tag}: milk yield is down {drop:.0f}%",
                    f"Averaging {recent:.1f} L/day over the last week, against {base:.1f} L/day in the two weeks before.",
                    "animal", str(animal_id), tag,
                    {"recent_l_day": round(recent, 2), "baseline_l_day": round(base, 2), "drop_pct": round(drop, 1)},
                    ["Check the udder and general health; a vet should diagnose any illness.", "Check feed and water intake and any recent change of ration.",
                     "Look for stress, heat or a change in milking routine."]))
        rejected = sum(float(r.quantity_liters) for r in items if r.rejected and r.production_date > today - timedelta(days=14))
        total = sum(float(r.quantity_liters) for r in items if r.production_date > today - timedelta(days=14))
        if total > 0 and rejected >= 5 and rejected / total >= 0.2:
            out.append(finding(
                "milk_rejected", "dairy", "medium", f"{tag}: {rejected / total * 100:.0f}% of the last two weeks' milk was rejected",
                f"{rejected:.1f} L rejected out of {total:.1f} L.", "animal", str(animal_id), tag,
                {"rejected_l": round(rejected, 1), "total_l": round(total, 1)},
                ["Check for mastitis signs and any treatment withdrawal period (ask a vet).", "Review milking hygiene."]))
    return out


# ---------------------------------------------------------------------------------------------------- inventory
async def inventory_findings(db: AsyncSession, org_id: uuid.UUID, today: date | None = None) -> list[dict]:
    from app.modules.inventory.models import InventoryItem, StockMovement
    from app.modules.inventory.taxonomy import FINANCE_CATEGORY_FOR_ITEM

    today = today or date.today()
    items = (await db.execute(select(InventoryItem).where(InventoryItem.organization_id == org_id))).scalars().all()
    stock = dict((await db.execute(select(StockMovement.item_id, func.coalesce(func.sum(StockMovement.quantity), 0)).where(
        StockMovement.organization_id == org_id).group_by(StockMovement.item_id))).all())
    since = today - timedelta(days=14)
    used = dict((await db.execute(select(StockMovement.item_id, func.coalesce(func.sum(func.abs(StockMovement.quantity)), 0)).where(
        StockMovement.organization_id == org_id, StockMovement.movement_type == "consumption",
        func.date(StockMovement.moved_at) > since).group_by(StockMovement.item_id))).all())
    out: list[dict] = []
    for it in items:
        on_hand = float(stock.get(it.id, 0) or 0)
        daily = float(used.get(it.id, 0) or 0) / 14.0
        is_feed = FINANCE_CATEGORY_FOR_ITEM.get(it.category) == "feed"
        if is_feed and daily > 0:
            cover = on_hand / daily
            if cover < FEED_COVER_DAYS:
                out.append(finding(
                    "feed_runway", "inventory", "high" if cover < 3 else "medium",
                    f"{it.name}: about {max(cover, 0):.0f} day{'s' if round(cover) != 1 else ''} of stock left",
                    f"{on_hand:g} {it.unit} in stock, used at about {daily:.1f} {it.unit}/day over the last two weeks.",
                    "item", str(it.id), it.name, {"on_hand": round(on_hand, 2), "daily_use": round(daily, 2), "days_cover": round(max(cover, 0), 1), "unit": it.unit},
                    ["Order more, allowing for the supplier's delivery time.", "Check the planned ration if the use is higher than expected."]))
                continue
        reorder = float(it.reorder_level or 0)
        if reorder > 0 and on_hand <= reorder and not is_feed:
            out.append(finding(
                "below_reorder", "inventory", "low", f"{it.name} is at or below its reorder level",
                f"{on_hand:g} {it.unit} in stock; reorder level is {reorder:g}.", "item", str(it.id), it.name,
                {"on_hand": round(on_hand, 2), "reorder_level": reorder, "unit": it.unit}, ["Reorder."]))
    return out


# ----------------------------------------------------------------------------------------------------- finance
async def finance_findings(db: AsyncSession, org_id: uuid.UUID, today: date | None = None) -> list[dict]:
    from app.modules.finance.models import FinanceTransaction as T

    today = today or date.today()
    start = today - timedelta(days=120)
    rows = (await db.execute(select(T.category, T.transaction_date, T.amount).where(
        T.organization_id == org_id, T.transaction_type == "expense", T.transaction_date > start, T.transaction_date <= today))).all()
    recent: dict[str, Decimal] = defaultdict(Decimal)
    earlier: dict[str, Decimal] = defaultdict(Decimal)
    for cat, d, amt in rows:
        (recent if d > today - timedelta(days=30) else earlier)[cat] += Decimal(str(amt))
    out: list[dict] = []
    for cat, now in recent.items():
        avg = earlier.get(cat, Decimal(0)) / 3
        if avg > 0 and now >= avg * Decimal(str(EXPENSE_SPIKE_RATIO)) and now - avg >= EXPENSE_SPIKE_MIN:
            out.append(finding(
                "expense_spike", "finance", "medium", f"{cat.replace('_', ' ').capitalize()} spending is {float(now / avg):.1f}x its usual level",
                f"KES {float(now):,.0f} in the last 30 days, against an average of KES {float(avg):,.0f} a month before.",
                "category", cat, cat, {"last_30_days": float(now), "monthly_average_before": float(round(avg, 2))},
                ["Look at the transactions in this category for one-off purchases or errors.", "Check whether prices or usage have gone up."]))
    return out


# ------------------------------------------------------------------------------------------------- receivables
async def receivables_findings(db: AsyncSession, org_id: uuid.UUID) -> list[dict]:
    from app.modules.receivables.service import balances

    data = await balances(db, org_id)
    out: list[dict] = []
    for c in data["customers"]:
        if c["days_outstanding"] >= DEBT_OVERDUE_DAYS:
            out.append(finding(
                "debt_overdue", "receivables", "high" if c["days_outstanding"] >= 90 else "medium",
                f"{c['customer_name'] or 'A customer'} owes KES {c['balance']:,.0f}, unpaid for {c['days_outstanding']} days",
                "The oldest unpaid charge is past the usual payment time.", "customer", c["customer_id"], c["customer_name"] or "customer",
                {"balance": c["balance"], "days_outstanding": c["days_outstanding"], "oldest_unpaid": c["oldest_unpaid"]},      # no phone or email
                ["Send a payment reminder.", "Agree a payment plan if needed."]))
    return out[:10]


DETECTORS = {"weights": weights_findings, "dairy": dairy_findings, "inventory": inventory_findings,
             "finance": finance_findings, "receivables": receivables_findings}


async def run_all(db: AsyncSession, org_id: uuid.UUID, permissions: set[str], areas: list[str] | None = None) -> list[dict]:
    """Findings for the areas the user may see, most serious first. A detector that fails never takes the others down."""
    import logging
    out: list[dict] = []
    for area, fn in DETECTORS.items():
        if (areas and area not in areas) or AREA_PERMISSION[area] not in permissions:
            continue
        try:
            out += await fn(db, org_id)
        except Exception:  # noqa: BLE001 - one broken detector must not blank the whole page
            logging.getLogger("advisor").exception("insight detector %s failed", area)
    out.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["area"], f["title"]))
    return out
