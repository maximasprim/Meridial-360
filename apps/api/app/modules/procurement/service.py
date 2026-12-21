import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import publish
from app.modules.procurement.models import (
    Supplier, PurchaseOrder, PurchaseOrderItem, PurchaseOrderStatusEvent, PurchaseOrderCounter,
)
from app.modules.procurement import schemas
from app.modules.inventory import schemas as inventory_schemas
from app.modules.finance.models import FinanceTransaction
from app.modules.inventory.service import record_movement as record_stock_movement
from app.modules.cycles.deps import CycleSel, apply_col, ensure_writable, get_cycle
from app.modules.identity.audit_trail import add_audit

# Spec §26: REQUEST -> APPROVAL -> PURCHASE ORDER -> RECEIVED -> INVOICED -> PAID.
# Same shape as commerce._ORDER_TRANSITIONS / livestock._ALLOWED_TRANSITIONS:
# an explicit table the router/service enforce, never a hard-coded if-chain.
_PO_TRANSITIONS: dict[str, set[str]] = {
    "requested": {"approved", "rejected", "cancelled"},
    "approved": {"ordered", "cancelled"},
    "ordered": {"received", "cancelled"},
    "received": {"invoiced"},
    "invoiced": {"paid"},
    "paid": set(),
    "rejected": set(),
    "cancelled": set(),
}


# ---- Suppliers -------------------------------------------------------------

async def create_supplier(db: AsyncSession, org_id: uuid.UUID, req: schemas.SupplierCreate) -> Supplier:
    supplier = Supplier(organization_id=org_id, **req.model_dump())
    db.add(supplier)
    await db.commit()
    await db.refresh(supplier)
    return supplier


async def get_supplier(db: AsyncSession, org_id: uuid.UUID, supplier_id: uuid.UUID) -> Supplier:
    result = await db.execute(
        select(Supplier).where(Supplier.id == supplier_id, Supplier.organization_id == org_id)
    )
    supplier = result.scalar_one_or_none()
    if not supplier:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Supplier not found")
    return supplier


async def list_suppliers(
    db: AsyncSession, org_id: uuid.UUID, is_active: bool | None = None, search: str | None = None,
) -> list[Supplier]:
    query = select(Supplier).where(Supplier.organization_id == org_id)
    if is_active is not None:
        query = query.where(Supplier.is_active == is_active)
    if search:
        like = f"%{search}%"
        query = query.where((Supplier.name.ilike(like)) | (Supplier.email.ilike(like)) | (Supplier.phone.ilike(like)))
    result = await db.execute(query.order_by(Supplier.name))
    return list(result.scalars().all())


async def update_supplier(
    db: AsyncSession, org_id: uuid.UUID, supplier_id: uuid.UUID, req: schemas.SupplierUpdate, user_id: uuid.UUID | None = None,
) -> Supplier:
    supplier = await get_supplier(db, org_id, supplier_id)
    changed = {f: v for f, v in req.model_dump(exclude_unset=True).items() if getattr(supplier, f) != v}
    if changed:
        add_audit(db, org_id, user_id, "procurement.supplier.update", "supplier", supplier.id,
                  {f: getattr(supplier, f) for f in changed}, changed)
    for field, value in changed.items():
        setattr(supplier, field, value)
    await db.commit()
    await db.refresh(supplier)
    return supplier


async def delete_supplier(db: AsyncSession, org_id: uuid.UUID, supplier_id: uuid.UUID, user_id: uuid.UUID | None = None) -> None:
    """Delete a supplier that was never used. One with purchase orders (even deleted ones, which stay on file) or assets pointing at
    it is refused - mark it inactive instead, which keeps the history intact."""
    from app.modules.assets.models import Asset
    supplier = await get_supplier(db, org_id, supplier_id)
    orders = (await db.execute(select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.supplier_id == supplier.id))).scalar_one()
    if orders:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"{supplier.name} has {orders} purchase order(s) on file, so it cannot be deleted. Mark the supplier inactive instead")
    assets = (await db.execute(select(func.count()).select_from(Asset).where(Asset.supplier_id == supplier.id))).scalar_one()
    if assets:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"{assets} asset(s) name {supplier.name} as their supplier. Change those assets first, or mark the supplier inactive instead")
    add_audit(db, org_id, user_id, "procurement.supplier.delete", "supplier", supplier.id, before={
        "name": supplier.name, "contact_person": supplier.contact_person, "phone": supplier.phone, "email": supplier.email,
        "address": supplier.address, "tax_pin": supplier.tax_pin, "products_supplied": supplier.products_supplied,
        "payment_terms": supplier.payment_terms, "is_active": supplier.is_active, "notes": supplier.notes})
    await db.delete(supplier)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Other records still depend on this supplier, so it cannot be deleted")


# ---- Purchase orders --------------------------------------------------------

async def _next_po_number(db: AsyncSession, org_id: uuid.UUID) -> str:
    """Row-locked per-org counter - identical pattern to
    finance.service._next_invoice_number."""
    result = await db.execute(
        select(PurchaseOrderCounter).where(PurchaseOrderCounter.organization_id == org_id).with_for_update()
    )
    counter = result.scalar_one_or_none()
    if not counter:
        counter = PurchaseOrderCounter(organization_id=org_id, next_number=1)
        db.add(counter)
        await db.flush()
    number = counter.next_number
    counter.next_number += 1
    from app.modules.identity.service import get_organization
    org = await get_organization(db, org_id)
    return f"{org.po_prefix}-{number:06d}"  # spec §60 - prefix is now org-configurable


def _total(items: list[PurchaseOrderItem] | list[schemas.PurchaseOrderItemCreate]) -> Decimal:
    # Quantized to money precision explicitly: unlike inventory's current_stock
    # (a DB Numeric(12,2) column with a guaranteed scale), this total is
    # computed in Python from arbitrary-exponent Decimal inputs, so left
    # unquantized it could serialize as e.g. "450" or "450.0000" depending on
    # the exponents of the multiplied operands.
    total = sum((Decimal(str(i.quantity)) * Decimal(str(i.unit_cost)) for i in items), Decimal("0"))
    return total.quantize(Decimal("0.01"))


def non_stock_totals(po: PurchaseOrder) -> dict[str, Decimal]:
    """What the order costs outside stock, by Finance category. Stock lines are left out on purpose: their cost reaches
    Finance when the stock is used, which is what keeps feed and drug costs per animal and per cycle right."""
    totals: dict[str, Decimal] = {}
    for item in po.items:
        if item.inventory_item_id is not None:
            continue
        category = item.expense_category or "other_expense"
        totals[category] = totals.get(category, Decimal("0")) + Decimal(str(item.quantity)) * Decimal(str(item.unit_cost))
    return {c: v.quantize(Decimal("0.01")) for c, v in totals.items() if v > 0}


async def _post_to_finance(db: AsyncSession, org_id: uuid.UUID, po: PurchaseOrder, user_id: uuid.UUID, on_date: date) -> int:
    """Book the order's non-stock lines as expenses (one entry per category), in the caller's transaction - so the payment
    and its Finance entries are saved together or not at all. Returns how many entries were made."""
    totals = non_stock_totals(po)
    if not totals:
        return 0
    supplier = await get_supplier(db, org_id, po.supplier_id)
    for category, amount in totals.items():
        db.add(FinanceTransaction(
            organization_id=org_id, production_cycle_id=po.production_cycle_id, transaction_type="expense", category=category,
            amount=amount, reference_type="purchase_order", reference_id=po.id, created_by=user_id, transaction_date=on_date,
            description=f"{po.po_number} - {supplier.name}"[:255],
            activity=None if category in ("seed", "fertilizer", "chemicals") else "general"))   # those three already imply "crops"
    po.finance_posted_at = datetime.now(timezone.utc)
    return len(totals)


def _to_out(po: PurchaseOrder) -> schemas.PurchaseOrderOut:
    # total_amount is derived, not stored (same reasoning as inventory's
    # current_stock - a stored total could drift from its line items).
    return schemas.PurchaseOrderOut(
        id=po.id, organization_id=po.organization_id, supplier_id=po.supplier_id,
        po_number=po.po_number, status=po.status, order_date=po.order_date,
        expected_delivery_date=po.expected_delivery_date, notes=po.notes,
        requested_by=po.requested_by, approved_by=po.approved_by, production_cycle_id=po.production_cycle_id,
        total_amount=_total(po.items), items=list(po.items), created_at=po.created_at,
        paid_on=po.paid_on, payment_method=po.payment_method, payment_reference=po.payment_reference,
        finance_recorded=po.finance_posted_at is not None, finance_amount=sum(non_stock_totals(po).values(), Decimal("0")),
    )


async def create_purchase_order(
    db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, req: schemas.PurchaseOrderCreate,
) -> schemas.PurchaseOrderOut:
    await get_supplier(db, org_id, req.supplier_id)  # 404s if it doesn't belong to this org
    await ensure_writable(db, org_id, req.production_cycle_id)

    po_number = await _next_po_number(db, org_id)
    po = PurchaseOrder(
        organization_id=org_id, supplier_id=req.supplier_id, po_number=po_number,
        status="requested", expected_delivery_date=req.expected_delivery_date,
        notes=req.notes, requested_by=user_id, production_cycle_id=req.production_cycle_id,
    )
    db.add(po)
    await db.flush()
    for item in req.items:
        db.add(PurchaseOrderItem(
            purchase_order_id=po.id, inventory_item_id=item.inventory_item_id,
            description=item.description, quantity=item.quantity, unit_cost=item.unit_cost, expense_category=item.expense_category,
        ))
    db.add(PurchaseOrderStatusEvent(
        purchase_order_id=po.id, from_status=None, to_status="requested",
        changed_by=user_id, changed_at=datetime.now(timezone.utc),
    ))
    await db.commit()
    await db.refresh(po)
    return _to_out(po)


async def get_purchase_order(db: AsyncSession, org_id: uuid.UUID, po_id: uuid.UUID) -> PurchaseOrder:
    result = await db.execute(
        select(PurchaseOrder).where(PurchaseOrder.id == po_id, PurchaseOrder.organization_id == org_id, PurchaseOrder.voided_at.is_(None))
    )
    po = result.scalar_one_or_none()
    if not po:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Purchase order not found")
    return po


async def _lock_purchase_order(db: AsyncSession, org_id: uuid.UUID, po_id: uuid.UUID) -> PurchaseOrder:
    result = await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == po_id, PurchaseOrder.organization_id == org_id, PurchaseOrder.voided_at.is_(None)).with_for_update(of=PurchaseOrder))
    po = result.scalar_one_or_none()
    if not po:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Purchase order not found")
    return po


async def record_in_finance(db: AsyncSession, org_id: uuid.UUID, po_id: uuid.UUID, user_id: uuid.UUID) -> schemas.PurchaseOrderOut:
    """For an order paid before payments were booked to Finance (or whose entries were never made): book its non-stock
    lines now. Safe to press twice - an order is only ever booked once."""
    po = await _lock_purchase_order(db, org_id, po_id)
    if po.status != "paid":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a paid purchase order can be recorded in Finance")
    if po.finance_posted_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This purchase order is already recorded in Finance")
    if await _post_to_finance(db, org_id, po, user_id, po.paid_on or date.today()) == 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Nothing to record: every line is a stock item, and stock is booked to Finance when it is used")
    await db.commit()
    await db.refresh(po)
    return _to_out(po)


async def get_purchase_order_detail(db: AsyncSession, org_id: uuid.UUID, po_id: uuid.UUID) -> schemas.PurchaseOrderDetailOut:
    po = await get_purchase_order(db, org_id, po_id)
    history = await db.execute(
        select(PurchaseOrderStatusEvent)
        .where(PurchaseOrderStatusEvent.purchase_order_id == po_id)
        .order_by(PurchaseOrderStatusEvent.changed_at)
    )
    base = _to_out(po)
    return schemas.PurchaseOrderDetailOut(**base.model_dump(), status_history=list(history.scalars().all()))


async def list_purchase_orders(
    db: AsyncSession, org_id: uuid.UUID, status_filter: str | None = None, supplier_id: uuid.UUID | None = None,
    cycle: CycleSel | None = None,
) -> list[schemas.PurchaseOrderOut]:
    query = apply_col(select(PurchaseOrder).where(PurchaseOrder.organization_id == org_id, PurchaseOrder.voided_at.is_(None)), PurchaseOrder.production_cycle_id, cycle)
    if status_filter:
        query = query.where(PurchaseOrder.status == status_filter)
    if supplier_id:
        query = query.where(PurchaseOrder.supplier_id == supplier_id)
    result = await db.execute(query.order_by(PurchaseOrder.created_at.desc()))
    return [_to_out(po) for po in result.scalars().all()]


# What each part of an order may still change, by how far it has got. Before goods are received nothing has reached the stock
# ledger or Finance, so everything can change; after, the lines, supplier and number are what those entries were written from.
_PRE_RECEIPT = ("requested", "approved", "ordered")
_ALWAYS_EDITABLE = ("notes", "expected_delivery_date", "order_date")
_LINE_FIELDS = ("po_number", "supplier_id", "items")


async def _ensure_cycle_not_closed(db: AsyncSession, org_id: uuid.UUID, cycle_id: uuid.UUID | None) -> None:
    if cycle_id is None:
        return
    cycle = await get_cycle(db, org_id, cycle_id)
    if cycle.status == "closed":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"This order belongs to production cycle '{cycle.name}', which is closed. Reopen it before changing the order")


def _po_snapshot(po: PurchaseOrder) -> dict:
    return {"po_number": po.po_number, "supplier_id": po.supplier_id, "status": po.status, "order_date": po.order_date,
            "expected_delivery_date": po.expected_delivery_date, "notes": po.notes, "production_cycle_id": po.production_cycle_id,
            "paid_on": po.paid_on, "payment_method": po.payment_method, "payment_reference": po.payment_reference,
            "items": [{"inventory_item_id": i.inventory_item_id, "description": i.description, "quantity": i.quantity,
                       "unit_cost": i.unit_cost, "expense_category": i.expense_category} for i in po.items]}


async def update_purchase_order(
    db: AsyncSession, org_id: uuid.UUID, po_id: uuid.UUID, user_id: uuid.UUID, req: schemas.PurchaseOrderUpdate,
) -> schemas.PurchaseOrderOut:
    po = await _lock_purchase_order(db, org_id, po_id)
    changes = req.model_dump(exclude_unset=True)
    await _ensure_cycle_not_closed(db, org_id, po.production_cycle_id)
    before = _po_snapshot(po)

    changes.pop("items", None)
    # the lines are dumped on their own with every field present (exclude_unset would drop an omitted inventory link or category)
    new_items = [i.model_dump() for i in req.items] if req.items is not None else None
    changed = {f: v for f, v in changes.items() if getattr(po, f) != v}
    if new_items is not None and [(i["inventory_item_id"], i["description"], Decimal(str(i["quantity"])), Decimal(str(i["unit_cost"])), i["expense_category"]) for i in new_items] \
            == [(i.inventory_item_id, i.description, Decimal(str(i.quantity)), Decimal(str(i.unit_cost)), i.expense_category) for i in po.items]:
        new_items = None                                                    # same lines as before: nothing to do

    # ---- what the order's stage allows -----------------------------------------------------------------------------
    touching_lines = [f for f in _LINE_FIELDS if f in changed or (f == "items" and new_items is not None)]
    if touching_lines and po.status not in _PRE_RECEIPT:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"This order is '{po.status}', so its lines, supplier and number are locked: they are what the stock and Finance entries were "
                            "written from" if po.status in ("received", "invoiced", "paid")
                            else f"This order is '{po.status}' and closed. Only its notes and dates can change")
    paying = [f for f in ("payment_method", "payment_reference", "paid_on") if f in changed]
    if paying and po.status != "paid":
        raise HTTPException(status.HTTP_409_CONFLICT, "Payment details can only be set on an order that has been paid")
    if "paid_on" in changed and po.finance_posted_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This payment is already in Finance with its date, and the ledger cannot be altered, so the payment date is locked")
    if "production_cycle_id" in changed:
        if po.finance_posted_at is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "This order's payment is already in Finance under its production cycle, so the cycle is locked")
        await ensure_writable(db, org_id, changed["production_cycle_id"])
    if "paid_on" in changed and changed["paid_on"] is not None and changed["paid_on"] > date.today():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The payment date cannot be in the future")

    # ---- references and uniqueness ---------------------------------------------------------------------------------
    if "supplier_id" in changed:
        await get_supplier(db, org_id, changed["supplier_id"])            # 404s if it is not this organisation's
    if "po_number" in changed:
        taken = (await db.execute(select(func.count()).select_from(PurchaseOrder).where(
            PurchaseOrder.organization_id == org_id, func.lower(PurchaseOrder.po_number) == changed["po_number"].lower(), PurchaseOrder.id != po.id))).scalar_one()
        if taken:
            raise HTTPException(status.HTTP_409_CONFLICT, f"Another purchase order already has the number {changed['po_number']}")
    if new_items is not None:
        from app.modules.inventory.models import InventoryItem
        wanted = {i["inventory_item_id"] for i in new_items if i["inventory_item_id"] is not None}
        if wanted:
            found = set((await db.execute(select(InventoryItem.id).where(InventoryItem.organization_id == org_id, InventoryItem.id.in_(wanted)))).scalars())
            if wanted - found:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "One of the stock items on the order was not found")

    # ---- apply -----------------------------------------------------------------------------------------------------
    for field, value in changed.items():
        setattr(po, field, value)
    if new_items is not None:
        for old in list(po.items):
            await db.delete(old)
        await db.flush()
        for i in new_items:
            db.add(PurchaseOrderItem(purchase_order_id=po.id, inventory_item_id=i["inventory_item_id"], description=i["description"],
                                     quantity=i["quantity"], unit_cost=i["unit_cost"], expense_category=i["expense_category"]))
    if changed or new_items is not None:
        await db.flush()
        await db.refresh(po)
        add_audit(db, org_id, user_id, "procurement.po.update", "purchase_order", po.id, before, _po_snapshot(po))
    await db.commit()
    await db.refresh(po)
    return _to_out(po)


async def delete_purchase_order(db: AsyncSession, org_id: uuid.UUID, po_id: uuid.UUID, user_id: uuid.UUID, reason: str | None = None) -> None:
    """Delete an order that never reached the supplier or the stock room: requested, rejected or cancelled. Its status history is
    append-only (the database refuses to remove it), so the order is voided - hidden from every list - and a full copy is kept in
    the audit log. An approved or ordered order has to be cancelled first; a received or paid one is part of the books and stays."""
    po = await _lock_purchase_order(db, org_id, po_id)
    if po.status in ("approved", "ordered"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"This order is '{po.status}'. Cancel it first, then it can be deleted")
    if po.status not in ("requested", "rejected", "cancelled"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"This order is '{po.status}': goods have been received or it is in the books, so it cannot be deleted")
    from app.modules.inventory.models import StockMovement
    if (await db.execute(select(func.count()).select_from(StockMovement).where(StockMovement.organization_id == org_id, StockMovement.reference == po.po_number))).scalar_one():
        raise HTTPException(status.HTTP_409_CONFLICT, "Stock has been recorded against this order's number, so it cannot be deleted")
    await _ensure_cycle_not_closed(db, org_id, po.production_cycle_id)
    snapshot = _po_snapshot(po)
    po.voided_at, po.voided_by, po.void_reason = datetime.now(timezone.utc), user_id, (reason or None)
    for line in list(po.items):                    # frees the stock items it named; the lines are kept in the audit entry
        await db.delete(line)
    add_audit(db, org_id, user_id, "procurement.po.delete", "purchase_order", po.id, before=snapshot, after={"voided": True, "reason": reason})
    await db.commit()


async def update_status(
    db: AsyncSession, org_id: uuid.UUID, po_id: uuid.UUID, user_id: uuid.UUID, req: schemas.PurchaseOrderStatusUpdate,
) -> schemas.PurchaseOrderOut:
    po = await _lock_purchase_order(db, org_id, po_id)         # two people clicking "paid" at once cannot both book it

    allowed = _PO_TRANSITIONS.get(po.status, set())
    if req.status == po.status:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Purchase order is already in that status")
    if req.status not in allowed:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot transition purchase order from '{po.status}' to '{req.status}'",
        )

    previous_status = po.status
    po.status = req.status
    if req.status == "approved":
        po.approved_by = user_id
    if req.status == "ordered" and not po.order_date:
        po.order_date = date.today()
    if req.status == "paid":
        paid_on = req.paid_on or date.today()
        po.paid_on, po.payment_method, po.payment_reference = paid_on, req.payment_method, req.payment_reference
        await _post_to_finance(db, org_id, po, user_id, paid_on)

    db.add(PurchaseOrderStatusEvent(
        purchase_order_id=po.id, from_status=previous_status, to_status=req.status,
        reason=req.reason, changed_by=user_id, changed_at=datetime.now(timezone.utc),
    ))

    # Spec §26 "RECEIVED" step + spec §9 "goods received" - this is the seam
    # that ties Procurement into the Inventory ledger, the same way
    # breeding.service reuses livestock.service.create_animal directly rather
    # than duplicating its logic (see docs/architecture.md shared-kernel note).
    # Only PO lines linked to a tracked InventoryItem create a movement; an
    # untracked line (e.g. a service charge) is received without one.
    if req.status == "received":
        for item in po.items:
            if item.inventory_item_id is None:
                continue
            await record_stock_movement(
                db, org_id, item.inventory_item_id, user_id,
                inventory_schemas.StockMovementCreate(
                    movement_type="purchase", quantity=item.quantity, unit_cost=item.unit_cost,
                    reference=po.po_number, notes=f"Received against {po.po_number}",
                ),
            )
        await publish("PurchaseOrderReceived", {
            "organization_id": str(org_id), "purchase_order_id": str(po.id), "po_number": po.po_number,
        })

    await db.commit()
    await db.refresh(po)
    return _to_out(po)
