"""Stock usage -> ledger expense, written in the same transaction as the stock movement, and the review of estimated costs.

Why this exists (two defects in the previous design, both fixed here):

  1. The expense used to be written by an event handler AFTER the movement was committed, in its own session. The event
     bus swallows handler errors, so a failure there left stock used up with no expense at all, silently. Now the
     movement, the expense and the link between them are added to ONE transaction by the caller (`stage_stock_expense`
     adds, the caller commits): all three exist or none do.
  2. The expense was dated "today on the server", not the day the stock was used. It now carries the day of the movement
     in the organisation's own time zone, so a backdated entry lands in the right month.

An expense whose cost was ESTIMATED (the caller gave no cost, so the oldest purchase prices were used - FIFO) is flagged
on its link row. Someone can later confirm it, or correct it when the real invoice arrives. The ledger is append-only,
so a correction never edits anything: it adds an adjusting ledger row for the difference and a review row that says so.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.finance.models import FinanceStockLink, FinanceTransaction, StockCostReview

CENT = Decimal("0.01")
# Movement types whose use of stock is an expense (purchases and opening balances are assets until used).
SPEND_TYPES = ("consumption", "wastage", "expired")


def money(value) -> Decimal:
    """Whole cents, rounded half up (the same rounding the database applies to a Numeric(12,2) column)."""
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def local_date(moment: datetime, tz_name: str | None) -> date:
    """The calendar day `moment` falls on for the organisation (not the server's)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        zone = ZoneInfo(tz_name or "Africa/Nairobi")
    except Exception:  # noqa: BLE001 - an unknown zone name must never block recording stock use
        zone = ZoneInfo("Africa/Nairobi")
    return moment.astimezone(zone).date()


def ledger_date(moment: datetime, tz_name: str | None) -> date:
    """The day a stock movement is booked on: the organisation's own calendar day, but never later than the server's today.

    The rest of the system measures "today" by the server's date, so between midnight Nairobi time and 03:00 (21:00-24:00
    UTC, when the two calendars disagree) an entry made right now would be dated tomorrow and drop out of every "up to
    today" report until the server catches up. A back-dated movement keeps its true day."""
    return min(local_date(moment, tz_name), date.today())


async def stage_stock_expense(
    db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, *, item, movement, unit_cost,
    estimated: bool, animal_id: uuid.UUID | None,
) -> FinanceTransaction:
    """Add (do NOT commit) the ledger expense for a stock movement, plus its link. The movement must already be added to
    the session; this flushes so both ids exist. Same fields as the expense the old handler wrote (so per-animal and
    per-category reports see no difference), with the true date and the user who recorded it."""
    from app.modules.identity.service import get_organization
    from app.modules.inventory.taxonomy import FINANCE_CATEGORY_FOR_ITEM

    org = await get_organization(db, org_id)
    await db.flush()
    amount = money(abs(Decimal(str(movement.quantity))) * Decimal(str(unit_cost)))
    txn = FinanceTransaction(
        organization_id=org_id, transaction_type="expense",
        category=FINANCE_CATEGORY_FOR_ITEM.get(item.category, "other_expense"),
        amount=amount, transaction_date=ledger_date(movement.moved_at, org.timezone),
        description=f"{movement.movement_type} of {item.name}"[:255],
        reference_type="animal" if animal_id else "manual", reference_id=animal_id, created_by=user_id,
    )
    db.add(txn)
    await db.flush()
    db.add(FinanceStockLink(organization_id=org_id, finance_transaction_id=txn.id, stock_movement_id=movement.id,
                            cost_estimated=bool(estimated)))
    return txn


# --------------------------------------------------------------------------------------------- estimated costs
async def _estimated_rows(db: AsyncSession, org_id: uuid.UUID, include_reviewed: bool = False):
    from app.modules.inventory.models import InventoryItem, StockMovement

    q = (select(FinanceStockLink, FinanceTransaction, StockMovement, InventoryItem, StockCostReview)
         .join(FinanceTransaction, FinanceTransaction.id == FinanceStockLink.finance_transaction_id)
         .join(StockMovement, StockMovement.id == FinanceStockLink.stock_movement_id)
         .join(InventoryItem, InventoryItem.id == StockMovement.item_id)
         .outerjoin(StockCostReview, StockCostReview.stock_movement_id == FinanceStockLink.stock_movement_id)
         .where(FinanceStockLink.organization_id == org_id, FinanceStockLink.cost_estimated.is_(True)))
    if not include_reviewed:
        q = q.where(StockCostReview.id.is_(None))
    return (await db.execute(q.order_by(FinanceTransaction.transaction_date.desc(), FinanceTransaction.created_at.desc()))).all()


async def list_estimated_costs(db: AsyncSession, org_id: uuid.UUID, include_reviewed: bool = False) -> dict:
    rows = await _estimated_rows(db, org_id, include_reviewed)
    out, pending_total, pending_count = [], Decimal("0"), 0
    for link, txn, mv, item, review in rows:
        if review is None:
            pending_total += Decimal(str(txn.amount)); pending_count += 1
        out.append({
            "movement_id": mv.id, "finance_transaction_id": txn.id, "item_id": item.id, "item_name": item.name,
            "movement_type": mv.movement_type, "quantity": abs(Decimal(str(mv.quantity))), "unit": item.unit,
            "unit_cost": Decimal(str(mv.unit_cost)), "amount": Decimal(str(txn.amount)), "category": txn.category,
            "transaction_date": txn.transaction_date, "animal_id": txn.reference_id if txn.reference_type == "animal" else None,
            "reviewed": review is not None,
            "corrected_unit_cost": Decimal(str(review.new_unit_cost)) if review is not None else None,
        })
    return {"pending_count": pending_count, "pending_amount": pending_total, "items": out}


async def estimated_unreviewed_total(db: AsyncSession, org_id: uuid.UUID, start: date, end: date) -> Decimal:
    """Spend in [start, end] that still rests on a cost estimate nobody has confirmed (for the Summary figure)."""
    q = (select(FinanceTransaction.amount)
         .join(FinanceStockLink, FinanceStockLink.finance_transaction_id == FinanceTransaction.id)
         .outerjoin(StockCostReview, StockCostReview.stock_movement_id == FinanceStockLink.stock_movement_id)
         .where(FinanceTransaction.organization_id == org_id, FinanceStockLink.cost_estimated.is_(True),
                StockCostReview.id.is_(None),
                FinanceTransaction.transaction_date >= start, FinanceTransaction.transaction_date <= end))
    return sum((Decimal(str(a)) for a in (await db.execute(q)).scalars()), Decimal("0"))


async def review_estimated_cost(
    db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, movement_id: uuid.UUID,
    unit_cost: Decimal | None, reason: str | None,
) -> dict:
    """Confirm an estimated cost (no unit_cost, or the same one) or correct it (a different unit_cost).

    A correction adds ONE adjusting ledger row for the difference (positive = it cost more than estimated, negative =
    less) with the same category, farm, activity, cycle and animal as the original, so every report keeps it with the
    original. Both rows are saved together or not at all."""
    from app.modules.inventory.models import StockMovement

    link = (await db.execute(select(FinanceStockLink).where(
        FinanceStockLink.organization_id == org_id, FinanceStockLink.stock_movement_id == movement_id))).scalar_one_or_none()
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No stock expense was recorded for that movement")
    if not link.cost_estimated:
        raise HTTPException(status.HTTP_409_CONFLICT, "That cost was entered by a person, not estimated - there is nothing to confirm")
    if (await db.execute(select(StockCostReview.id).where(StockCostReview.stock_movement_id == movement_id))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "That estimated cost has already been reviewed")

    movement = (await db.execute(select(StockMovement).where(StockMovement.id == movement_id))).scalar_one()
    original = (await db.execute(select(FinanceTransaction).where(FinanceTransaction.id == link.finance_transaction_id))).scalar_one()
    old_cost = money(movement.unit_cost)
    new_cost = money(unit_cost) if unit_cost is not None else old_cost
    if new_cost < 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A unit cost cannot be negative")

    delta = money(abs(Decimal(str(movement.quantity))) * (new_cost - old_cost))
    adjustment_id = None
    if delta != 0:
        adj = FinanceTransaction(
            organization_id=org_id, production_cycle_id=original.production_cycle_id, transaction_type="expense",
            category=original.category, amount=delta, transaction_date=date.today(), farm_id=original.farm_id,
            activity=original.activity, reference_type=original.reference_type, reference_id=original.reference_id,
            description=f"Cost correction: {original.description or 'stock use'} ({old_cost} -> {new_cost} per unit)"[:255],
            created_by=user_id)
        db.add(adj)
        await db.flush()
        adjustment_id = adj.id
    db.add(StockCostReview(organization_id=org_id, stock_movement_id=movement_id, old_unit_cost=old_cost, new_unit_cost=new_cost,
                           adjustment_transaction_id=adjustment_id, reason=(reason or None), reviewed_by=user_id))
    await db.commit()
    return {"movement_id": movement_id, "old_unit_cost": old_cost, "new_unit_cost": new_cost, "adjustment": delta,
            "adjustment_transaction_id": adjustment_id, "status": "corrected" if delta != 0 else "confirmed"}


async def link_info(db: AsyncSession, org_id: uuid.UUID, txn_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict]:
    """For a page of ledger rows: which came from stock use, whether their cost is an unreviewed estimate."""
    if not txn_ids:
        return {}
    rows = (await db.execute(
        select(FinanceStockLink.finance_transaction_id, FinanceStockLink.stock_movement_id, FinanceStockLink.cost_estimated,
               StockCostReview.id)
        .outerjoin(StockCostReview, StockCostReview.stock_movement_id == FinanceStockLink.stock_movement_id)
        .where(FinanceStockLink.organization_id == org_id, FinanceStockLink.finance_transaction_id.in_(txn_ids)))).all()
    return {t: {"stock_movement_id": m, "cost_estimated": bool(est and review_id is None), "cost_reviewed": review_id is not None}
            for t, m, est, review_id in rows}
