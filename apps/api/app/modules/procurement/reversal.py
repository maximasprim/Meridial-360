"""Reverse a purchase order that has already reached the stock room or the books (received, invoiced or paid).

Nothing is erased: the stock and Finance ledgers are append-only, so every entry the order created gets an equal and
opposite one, dated like the original so that past months net to zero. The order is then voided (hidden from lists) and
a full copy is kept in the audit log. Farm Owner only.
"""
import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cycles.deps import ensure_writable
from app.modules.finance import asset_capital
from app.modules.finance.models import CashAccountAssignment, FinanceAssetLink, FinanceTransaction
from app.modules.identity.audit_trail import add_audit
from app.modules.inventory.models import InventoryItem, StockMovement
from app.modules.inventory.service import _fifo_layers_remaining, current_stock
from app.modules.procurement import service

logger = logging.getLogger(__name__)
REVERSIBLE = ("received", "invoiced", "paid")
FINANCE_REVERSAL_REF = "purchase_order_void"      # its own type: one "purchase_order" entry per category is enforced
STOCK_REVERSAL_TYPE = "purchase_reversal"


async def _collect(db: AsyncSession, org_id: uuid.UUID, po) -> dict:
    """Everything the order wrote, and every reason it cannot be undone right now."""
    blockers: list[str] = []
    if po.status not in REVERSIBLE:
        blockers.append(f"This order is '{po.status}'. Use Delete (cancel it first if it is approved or ordered).")

    entries = (await db.execute(select(FinanceTransaction).where(
        FinanceTransaction.organization_id == org_id, FinanceTransaction.reference_type == "purchase_order",
        FinanceTransaction.reference_id == po.id).order_by(FinanceTransaction.category))).scalars().all()
    movements = (await db.execute(select(StockMovement).where(
        StockMovement.organization_id == org_id, StockMovement.movement_type == "purchase",
        StockMovement.reference == po.po_number,
        StockMovement.notes == f"Received against {po.po_number}"))).scalars().all()

    wanted: dict[tuple[uuid.UUID, Decimal], Decimal] = {}
    for m in movements:
        key = (m.item_id, Decimal(str(m.unit_cost or 0)))
        wanted[key] = wanted.get(key, Decimal("0")) + Decimal(str(m.quantity))
    items: dict[uuid.UUID, InventoryItem] = {}
    totals: dict[uuid.UUID, Decimal] = {}
    for (item_id, cost), qty in wanted.items():
        items[item_id] = await db.get(InventoryItem, item_id)
        totals[item_id] = totals.get(item_id, Decimal("0")) + qty
        # oldest stock is used first, so this delivery is untouched only if all of it is still in its own layer
        left = sum((l[0] for l in await _fifo_layers_remaining(db, item_id) if l[2] == po.po_number and l[1] == cost), Decimal("0"))
        if left < qty:
            blockers.append(f"{items[item_id].name}: {qty - left:f} of the {qty:f} {items[item_id].unit} received on this order "
                            "has already been used or removed, so the delivery cannot be taken back.")
    for item_id, qty in totals.items():
        item = items[item_id]
        if not item.allow_negative_stock and await current_stock(db, item_id) < qty:
            if not any(b.startswith(f"{item.name}:") for b in blockers):
                blockers.append(f"{item.name}: there is less than {qty:f} {item.unit} in stock now.")

    for cycle_id in {po.production_cycle_id, *(e.production_cycle_id for e in entries), *(m.production_cycle_id for m in movements)}:
        try:
            await ensure_writable(db, org_id, cycle_id)
        except HTTPException as e:
            blockers.append(str(e.detail))

    links = await asset_capital.effective_links(db, org_id, [e.id for e in entries]) if entries else {}
    paid_stock = Decimal("0")
    if po.status == "paid":
        paid_stock = sum((Decimal(str(i.quantity)) * Decimal(str(i.unit_cost)) for i in po.items if i.inventory_item_id), Decimal("0"))
    return {"entries": entries, "movements": movements, "items": items, "links": links, "blockers": blockers, "paid_stock": paid_stock}


def _preview(po, found: dict) -> dict:
    return {
        "po_number": po.po_number,
        "can_reverse": not found["blockers"],
        "blockers": found["blockers"],
        "finance": [{"category": e.category, "amount": str(e.amount), "date": e.transaction_date.isoformat()} for e in found["entries"]],
        "stock": [{"item": found["items"][m.item_id].name, "quantity": str(m.quantity), "unit": found["items"][m.item_id].unit}
                  for m in found["movements"]],
        "stock_payment": str(found["paid_stock"].quantize(Decimal("0.01"))),
        "asset_links": sum(1 for per_asset in found["links"].values() for amount in per_asset.values() if amount > 0),
    }


async def preview(db: AsyncSession, org_id: uuid.UUID, po_id: uuid.UUID) -> dict:
    po = await service.get_purchase_order(db, org_id, po_id)
    return _preview(po, await _collect(db, org_id, po))


async def reverse(db: AsyncSession, org_id: uuid.UUID, po_id: uuid.UUID, user_id: uuid.UUID, reason: str) -> dict:
    """Run the reversal; if the database refuses a row, undo everything and say so in plain words.

    An unhandled database error becomes a bare 500 with no CORS headers, which the browser reports as a dropped
    connection - so the screen could only say "please try again". A normal error response carries the reason.
    """
    try:
        return await _reverse(db, org_id, po_id, user_id, reason)
    except IntegrityError as exc:
        await db.rollback()
        logger.exception("purchase order reversal rejected by the database (po_id=%s)", po_id)
        hint = " The database may be missing its latest update (run the database migrations)." if "valid_movement_type" in str(exc.orig) else ""
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                            "The database refused part of this reversal, so nothing was changed." + hint) from exc


async def _reverse(db: AsyncSession, org_id: uuid.UUID, po_id: uuid.UUID, user_id: uuid.UUID, reason: str) -> dict:
    po = await service._lock_purchase_order(db, org_id, po_id)      # a second click finds it voided: 404, never twice
    found = await _collect(db, org_id, po)
    if found["blockers"]:
        raise HTTPException(status.HTTP_409_CONFLICT, " ".join(found["blockers"]))
    done = _preview(po, found)
    snapshot = service._po_snapshot(po)

    for e in found["entries"]:
        undo = FinanceTransaction(
            id=uuid.uuid4(), organization_id=org_id, production_cycle_id=e.production_cycle_id, transaction_type=e.transaction_type,
            category=e.category, amount=-Decimal(str(e.amount)), currency=e.currency, reference_type=FINANCE_REVERSAL_REF,
            reference_id=po.id, description=f"Reversal of {e.description or po.po_number}"[:255],
            transaction_date=e.transaction_date, farm_id=e.farm_id, activity=e.activity, created_by=user_id)
        db.add(undo)
        # if someone told the books which account the original went through, the reversal goes back through the same one
        account = (await db.execute(select(CashAccountAssignment.payment_account).where(
            CashAccountAssignment.organization_id == org_id, CashAccountAssignment.source_id == e.id)
            .order_by(CashAccountAssignment.created_at.desc(), CashAccountAssignment.id.desc()).limit(1))).scalar_one_or_none()
        if account:
            db.add(CashAccountAssignment(organization_id=org_id, source_id=undo.id, payment_account=account, created_by=user_id))
        for asset_id, amount in found["links"].get(e.id, {}).items():
            if amount > 0:                                  # the asset stays; this payment no longer counts towards it
                db.add(FinanceAssetLink(organization_id=org_id, finance_transaction_id=e.id, asset_id=asset_id, amount=0, created_by=user_id))

    for m in found["movements"]:
        db.add(StockMovement(
            organization_id=org_id, item_id=m.item_id, movement_type=STOCK_REVERSAL_TYPE, quantity=-Decimal(str(m.quantity)),
            unit_cost=m.unit_cost, reference=po.po_number, notes=f"Reversal of {po.po_number}: {reason}"[:255],
            performed_by=user_id, moved_at=m.moved_at, production_cycle_id=m.production_cycle_id))

    po.voided_at, po.voided_by, po.void_reason = datetime.now(timezone.utc), user_id, reason
    for line in list(po.items):                             # as with Delete: the lines live on in the audit entry
        await db.delete(line)
    add_audit(db, org_id, user_id, "procurement.po.reverse", "purchase_order", po.id, before=snapshot, after={**done, "reason": reason})
    await db.commit()
    return done