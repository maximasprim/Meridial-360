"""Managing what is INSIDE a batch (intake or sale).

  * see the animals in an intake batch / a sale batch
  * move animals from one intake batch to another, or take a mistaken one out of its batch
  * change a sale line (weight, price, customer, salesperson, or move it to another sale batch)
  * reverse an exit (a sale, cull or death) so the animal is back on the farm

Money rules, in one place (the same ones the rest of the system lives by):

* The finance ledger and the customer-account ledger are append-only. A sale is NEVER edited or deleted from them:
  reversing it adds an offsetting row (a negative income row for a cash sale, a write-off of the charge for a credit
  sale), keyed `feedlot_sale_void` and backed by a unique index (migration 0062), so it can happen at most once.
* A credit sale that the customer has already paid against (or that was already written off) is NOT reversed here: their
  balance would be wrong. It must be corrected from Receivables first.
* Changing the money of a sale (weight, price, customer, date) is "reverse the old sale, record the new one" in ONE
  transaction, so the books show exactly what happened and a failure leaves everything as it was.
* The exit row itself is deleted so every existing report, worksheet export and cycle summary sees the animal as unsold
  without any of them having to change. What it held is kept forever in `feedlot_exit_reversals` (append-only), which also
  remembers the exit's cycle so the original ledger rows and their reversals keep landing in the same cycle.
* Closed production cycles stay frozen: nothing here touches an animal, batch or sale in a closed cycle.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.customers.models import Customer
from app.modules.cycles.deps import ensure_writable
from app.modules.feedlot import schemas, service
from app.modules.feedlot.models import (
    FeedlotAnimal, FeedlotExit, FeedlotExitReversal, IntakeBatch, SaleBatch, WorksheetVersion,
)
from app.modules.finance.models import FinanceTransaction
from app.modules.identity.models import AuditLog
from app.modules.livestock import service as livestock_service
from app.modules.livestock.models import INACTIVE_STATUSES, Animal, AnimalEvent
from app.modules.receivables.models import AccountEntry

VOID_REF = "feedlot_sale_void"
SALE_REF = "feedlot_sale"
_TERMINAL_FOR_EXIT = {"sold": "sold", "culled": "culled", "died": "deceased"}
FINANCE_NOTE = ("The animal's purchase cost follows its new batch. If Finance already holds the old purchase amount, "
                "preview and apply Finance alignment (Feedlot > Worksheet) to bring the ledger in line.")


def _money(v) -> Decimal:
    return Decimal(str(v if v is not None else 0))


def _audit(db: AsyncSession, org_id, user_id, action: str, entity_type: str, entity_id, before: dict | None, after: dict | None) -> None:
    db.add(AuditLog(organization_id=org_id, user_id=user_id, action=action, entity_type=entity_type,
                    entity_id=entity_id, previous_value=before, new_value=after))


# ------------------------------------------------------------------------------------------- views
async def intake_batch_animals(db: AsyncSession, org_id: uuid.UUID, batch_id: uuid.UUID) -> dict:
    batch = await service.get_intake_batch(db, org_id, batch_id)
    rows = (await db.execute(
        select(FeedlotAnimal, Animal, FeedlotExit, SaleBatch)
        .join(Animal, Animal.id == FeedlotAnimal.animal_id)
        .outerjoin(FeedlotExit, FeedlotExit.animal_id == FeedlotAnimal.animal_id)
        .outerjoin(SaleBatch, SaleBatch.id == FeedlotExit.sale_batch_id)
        .where(FeedlotAnimal.organization_id == org_id, FeedlotAnimal.intake_batch_id == batch.id)
        .order_by(Animal.animal_number))).all()
    animals = []
    for fa, a, ex, sb in rows:
        animals.append({
            "animal_id": str(a.id), "tag": a.animal_number, "ear_tag": a.ear_tag, "status": a.status,
            "entry_weight_kg": float(fa.entry_weight_kg) if fa.entry_weight_kg is not None else None,
            "current_weight_kg": float(a.current_weight) if a.current_weight is not None else None,
            "received_on": fa.received_on.isoformat(),
            "exit": None if ex is None else {
                "exit_id": str(ex.id), "exit_type": ex.exit_type, "exit_date": ex.exit_date.isoformat(),
                "exit_weight_kg": float(ex.exit_weight_kg) if ex.exit_weight_kg is not None else None,
                "price_per_kg": float(ex.price_per_kg) if ex.price_per_kg is not None else None,
                "amount": float(ex.amount or 0), "reason": ex.reason,
                "sale_batch_id": str(ex.sale_batch_id) if ex.sale_batch_id else None,
                "sale_batch_number": sb.batch_number if sb else None},
        })
    exited = sum(1 for x in animals if x["exit"])
    return {"batch_id": str(batch.id), "name": batch.name, "head_purchased": batch.head_purchased,
            "head_registered": len(animals), "head_exited": exited, "head_on_farm": len(animals) - exited,
            "animals": animals}


async def sale_batch_animals(db: AsyncSession, org_id: uuid.UUID, batch_id: uuid.UUID) -> dict:
    batch = await service.get_sale_batch(db, org_id, batch_id)
    rows = (await db.execute(
        select(FeedlotExit, Animal, FeedlotAnimal, IntakeBatch, Customer.name)
        .join(Animal, Animal.id == FeedlotExit.animal_id)
        .outerjoin(FeedlotAnimal, FeedlotAnimal.animal_id == FeedlotExit.animal_id)
        .outerjoin(IntakeBatch, IntakeBatch.id == FeedlotAnimal.intake_batch_id)
        .outerjoin(Customer, Customer.id == FeedlotExit.customer_id)
        .where(FeedlotExit.organization_id == org_id, FeedlotExit.sale_batch_id == batch.id)
        .order_by(Animal.animal_number))).all()
    ids = [ex.id for ex, *_ in rows]
    settled: dict[uuid.UUID, Decimal] = {}
    if ids:        # payments / write-offs already applied to these credit sales
        for rid, tot in (await db.execute(
                select(AccountEntry.reference_id, func.coalesce(func.sum(AccountEntry.amount), 0))
                .where(AccountEntry.organization_id == org_id, AccountEntry.reference_type == SALE_REF,
                       AccountEntry.entry_type.in_(("payment", "writeoff")), AccountEntry.reference_id.in_(ids))
                .group_by(AccountEntry.reference_id))).all():
            settled[rid] = _money(tot)
    animals, weight, amount = [], Decimal("0"), Decimal("0")
    for ex, a, _fa, ib, cust in rows:
        weight += _money(ex.exit_weight_kg) if ex.exit_type == "sold" else 0
        amount += _money(ex.amount)
        paid = settled.get(ex.id, Decimal("0"))
        animals.append({
            "exit_id": str(ex.id), "animal_id": str(a.id), "tag": a.animal_number, "exit_type": ex.exit_type,
            "exit_date": ex.exit_date.isoformat(),
            "exit_weight_kg": float(ex.exit_weight_kg) if ex.exit_weight_kg is not None else None,
            "price_per_kg": float(ex.price_per_kg) if ex.price_per_kg is not None else None,
            "amount": float(ex.amount or 0),
            "customer_id": str(ex.customer_id) if ex.customer_id else None, "customer_name": cust,
            "salesperson": ex.salesperson, "payment": "credit" if ex.customer_id else "cash",
            "settled_amount": float(paid),
            "locked_reason": (f"The customer has already paid or been credited KES {float(paid):,.0f} against this sale. "
                              "Correct it from Receivables first.") if paid > 0 else None,
            "intake_batch_id": str(ib.id) if ib else None, "intake_batch_name": ib.name if ib else None})
    return {"batch_id": str(batch.id), "batch_number": batch.batch_number, "sold_on": batch.sold_on.isoformat(),
            "head_sold": len(animals), "total_weight_kg": float(weight), "total_amount": float(amount), "animals": animals}


# ---------------------------------------------------------------------------------- intake batches
async def transfer_animals(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, batch_id: uuid.UUID,
                           req: schemas.TransferAnimalsRequest) -> dict:
    """Move animals from this intake batch into another one (correcting where they were registered).
    The animal takes on its new batch's delivery date and per-head cost, exactly as if it had been registered there."""
    src = await service.get_intake_batch(db, org_id, batch_id)
    dst = await service.get_intake_batch(db, org_id, req.to_batch_id)
    if src.id == dst.id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose a different batch to move the animals to")
    await service._guard_cycle_move(db, org_id, src.production_cycle_id, dst.production_cycle_id)
    src_name, dst_name, dst_per_head, dst_day = src.name, dst.name, _money(dst.landed_cost_per_head), dst.delivered_on
    src_id, dst_id = src.id, dst.id
    results, tags = [], []
    for aid in dict.fromkeys(req.animal_ids):
        row = (await db.execute(
            select(FeedlotAnimal, Animal).join(Animal, Animal.id == FeedlotAnimal.animal_id)
            .where(FeedlotAnimal.organization_id == org_id, FeedlotAnimal.animal_id == aid).with_for_update())).first()
        if not row:
            results.append({"animal_id": str(aid), "status": "not_found"})
            continue
        fa, animal = row
        if fa.intake_batch_id != src_id:
            results.append({"animal_id": str(aid), "tag": animal.animal_number, "status": "not_in_batch"})
            continue
        fa.intake_batch_id, fa.received_on = dst_id, dst_day
        animal.acquisition_date = dst_day
        if dst_per_head > 0:
            animal.acquisition_cost = dst_per_head
        await livestock_service._record_event(db, animal.id, "feedlot_batch_transferred", recorded_by=user_id,
                                              data={"from": src_name, "to": dst_name, "reason": req.reason})
        tags.append(animal.animal_number)
        results.append({"animal_id": str(aid), "tag": animal.animal_number, "status": "moved"})
    if tags:
        _audit(db, org_id, user_id, "feedlot.batch_transfer", "intake_batch", src_id,
               {"batch": src_name}, {"to_batch": dst_name, "animals": tags, "reason": req.reason})
    await db.commit()
    return {"moved": len(tags), "results": results, "note": FINANCE_NOTE if tags else None}


async def remove_animals(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, batch_id: uuid.UUID,
                         req: schemas.RemoveAnimalsRequest) -> dict:
    """Take animals out of this batch (e.g. registered here by mistake). Non-destructive: the animal stays in the
    Livestock register with all its history, it just stops being a feedlot animal of this batch. An animal that has
    already left (sold / culled / died) must have that exit reversed first."""
    batch = await service.get_intake_batch(db, org_id, batch_id)
    await service._assert_batch_cycle_open(db, org_id, batch)
    batch_id_, batch_name = batch.id, batch.name
    results, tags = [], []
    for aid in dict.fromkeys(req.animal_ids):
        row = (await db.execute(
            select(FeedlotAnimal, Animal).join(Animal, Animal.id == FeedlotAnimal.animal_id)
            .where(FeedlotAnimal.organization_id == org_id, FeedlotAnimal.animal_id == aid).with_for_update())).first()
        if not row:
            results.append({"animal_id": str(aid), "status": "not_found"})
            continue
        fa, animal = row
        if fa.intake_batch_id != batch_id_:
            results.append({"animal_id": str(aid), "tag": animal.animal_number, "status": "not_in_batch"})
            continue
        if (await db.execute(select(FeedlotExit.id).where(FeedlotExit.animal_id == animal.id))).first():
            results.append({"animal_id": str(aid), "tag": animal.animal_number, "status": "has_exit",
                            "detail": "It has already left the feedlot. Reverse that exit first."})
            continue
        await db.delete(fa)
        await livestock_service._record_event(db, animal.id, "feedlot_batch_removed", recorded_by=user_id,
                                              data={"batch": batch_name, "reason": req.reason})
        tags.append(animal.animal_number)
        results.append({"animal_id": str(aid), "tag": animal.animal_number, "status": "removed"})
    if tags:
        _audit(db, org_id, user_id, "feedlot.batch_remove_animals", "intake_batch", batch_id_,
               {"batch": batch_name}, {"animals": tags, "reason": req.reason})
    await db.commit()
    return {"removed": len(tags), "results": results}


# ----------------------------------------------------------------------------------------- exits
async def _worksheet_warning(db: AsyncSession, org_id: uuid.UUID) -> bool:
    n = (await db.execute(select(func.count(WorksheetVersion.id)).where(
        WorksheetVersion.organization_id == org_id, WorksheetVersion.source.in_(("upload", "sync"))))).scalar_one()
    return bool(n)


async def _restore_status(db: AsyncSession, animal: Animal) -> str:
    """The status the animal had before the exit: read from the timeline entry the exit wrote; 'active' if unknown."""
    cur = animal.status
    if cur not in INACTIVE_STATUSES:
        return cur
    ev = (await db.execute(select(AnimalEvent).where(
        AnimalEvent.animal_id == animal.id, AnimalEvent.event_type == f"status_changed:{cur}")
        .order_by(AnimalEvent.event_at.desc()).limit(1))).scalar_one_or_none()
    prev = (ev.data or {}).get("from") if ev else None
    return prev if prev and prev not in INACTIVE_STATUSES else "active"


async def _reverse_core(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, exit_id: uuid.UUID, reason: str,
                        kind: str = "reversed") -> dict:
    """Everything a reversal does, WITHOUT committing (so an edit can reverse and re-record as one unit)."""
    ex = (await db.execute(select(FeedlotExit).where(FeedlotExit.id == exit_id, FeedlotExit.organization_id == org_id)
                           .with_for_update())).scalar_one_or_none()
    if not ex:
        raise service._404("Exit")
    animal = (await db.execute(select(Animal).where(Animal.id == ex.animal_id).with_for_update())).scalar_one()
    closed = await service._closed_cycle_name(db, org_id, [animal.id])
    if closed:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"{animal.animal_number} belongs to closed production cycle '{closed}'. Reopen it first.")
    if ex.sale_batch_id:
        sb = await service.get_sale_batch(db, org_id, ex.sale_batch_id)
        await ensure_writable(db, org_id, sb.production_cycle_id)

    # ---- money: offset what the sale posted, never edit or delete it
    ledger = "none"
    if ex.exit_type == "sold":
        cash = (await db.execute(select(FinanceTransaction).where(
            FinanceTransaction.organization_id == org_id, FinanceTransaction.reference_type == SALE_REF,
            FinanceTransaction.reference_id == ex.id))).scalar_one_or_none()
        charge = (await db.execute(select(AccountEntry).where(
            AccountEntry.organization_id == org_id, AccountEntry.reference_type == SALE_REF,
            AccountEntry.reference_id == ex.id, AccountEntry.entry_type == "charge"))).scalar_one_or_none()
        if charge is not None:
            settled = (await db.execute(select(func.coalesce(func.sum(AccountEntry.amount), 0)).where(
                AccountEntry.organization_id == org_id, AccountEntry.reference_type == SALE_REF,
                AccountEntry.reference_id == ex.id, AccountEntry.entry_type.in_(("payment", "writeoff"))))).scalar_one()
            if _money(settled) > 0:
                raise HTTPException(status.HTTP_409_CONFLICT, (
                    f"The customer has already paid or been credited KES {float(_money(settled)):,.0f} against this sale. "
                    "Correct it from Receivables first, then reverse the sale."))
        label = f"{animal.animal_number}: {reason}"[:230]
        try:
            if cash is not None:
                db.add(FinanceTransaction(
                    organization_id=org_id, production_cycle_id=cash.production_cycle_id, transaction_type=cash.transaction_type,
                    category=cash.category, amount=-_money(cash.amount), transaction_date=date.today(),
                    farm_id=cash.farm_id, activity=cash.activity, description=f"VOID sale of {label}"[:255],
                    reference_type=VOID_REF, reference_id=ex.id, created_by=user_id))
                ledger = "cash_income_reversed"
            if charge is not None:
                db.add(AccountEntry(
                    organization_id=org_id, production_cycle_id=charge.production_cycle_id, customer_id=charge.customer_id,
                    entry_type="writeoff", amount=charge.amount, entry_date=date.today(), reference_type=VOID_REF,
                    reference_id=ex.id, description=f"Sale reversed - {label}"[:255], farm_id=charge.farm_id,
                    activity=charge.activity, created_by=user_id))
                ledger = "customer_charge_cancelled"
            await db.flush()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, "This sale has already been reversed in the ledger")

    # ---- remember what it was, then take the exit away
    fa = (await db.execute(select(FeedlotAnimal).where(FeedlotAnimal.animal_id == animal.id))).scalar_one_or_none()
    cycle_id = None
    if fa is not None:
        cycle_id = (await db.execute(select(IntakeBatch.production_cycle_id).where(IntakeBatch.id == fa.intake_batch_id))).scalar_one_or_none()
    restored = await _restore_status(db, animal)
    snap = dict(exit_type=ex.exit_type, amount=_money(ex.amount), tag=animal.animal_number,
                weight=float(ex.exit_weight_kg) if ex.exit_weight_kg is not None else None)
    db.add(FeedlotExitReversal(
        organization_id=org_id, exit_id=ex.id, animal_id=animal.id, intake_batch_id=fa.intake_batch_id if fa else None,
        production_cycle_id=cycle_id, sale_batch_id=ex.sale_batch_id, exit_type=ex.exit_type, exit_date=ex.exit_date,
        exit_weight_kg=ex.exit_weight_kg, price_per_kg=ex.price_per_kg, amount=ex.amount or 0, customer_id=ex.customer_id,
        salesperson=ex.salesperson, exit_reason=ex.reason, restored_status=restored, reason=reason[:255], kind=kind,
        reversed_by=user_id))
    prev_status = animal.status
    ex_id, ex_type = ex.id, ex.exit_type
    await db.delete(ex)
    await db.flush()          # the exit row must be gone before a replacement sale can be inserted (animal_id is unique)
    if prev_status in INACTIVE_STATUSES and restored != prev_status:
        animal.status = restored
        await livestock_service._record_event(db, animal.id, f"status_changed:{restored}", recorded_by=user_id,
                                              data={"from": prev_status, "to": restored,
                                                    "reason": f"{ex_type} reversed: {reason}"})
    await livestock_service._record_event(db, animal.id, "feedlot_exit_reversed" if kind == "reversed" else "feedlot_sale_edited",
                                          recorded_by=user_id,
                                          data={"exit_type": ex_type, "amount": str(snap["amount"]), "reason": reason})
    _audit(db, org_id, user_id, "feedlot.exit_reversed" if kind == "reversed" else "feedlot.sale_edited", "feedlot_exit", ex_id,
           {"animal": snap["tag"], "exit_type": ex_type, "amount": str(snap["amount"]), "weight_kg": snap["weight"]},
           {"restored_status": restored, "ledger": ledger, "reason": reason})
    return {"animal": animal, "restored_status": restored, "ledger": ledger, "exit_type": ex_type, "amount": float(snap["amount"])}


async def reverse_exit(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, exit_id: uuid.UUID, reason: str) -> dict:
    res = await _reverse_core(db, org_id, user_id, exit_id, reason)
    animal = res["animal"]
    out = {"animal_id": str(animal.id), "tag": animal.animal_number, "exit_type": res["exit_type"],
           "restored_status": res["restored_status"], "ledger": res["ledger"], "amount": res["amount"]}
    await db.commit()
    out["worksheet_warning"] = await _worksheet_warning(db, org_id)
    return out


async def edit_sale(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, exit_id: uuid.UUID, req: schemas.EditSaleRequest) -> dict:
    ex = (await db.execute(select(FeedlotExit).where(FeedlotExit.id == exit_id, FeedlotExit.organization_id == org_id))).scalar_one_or_none()
    if not ex:
        raise service._404("Sale")
    if ex.exit_type != "sold":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a sale can be edited. Reverse a cull or death instead.")
    sent = req.model_fields_set
    old_weight, old_price = _money(ex.exit_weight_kg), _money(ex.price_per_kg)
    weight = _money(req.exit_weight_kg) if "exit_weight_kg" in sent and req.exit_weight_kg is not None else old_weight
    price = _money(req.price_per_kg) if "price_per_kg" in sent and req.price_per_kg is not None else old_price
    customer_id = req.customer_id if "customer_id" in sent else ex.customer_id
    salesperson = ((req.salesperson or None) if "salesperson" in sent else ex.salesperson)
    new_batch_id = req.sale_batch_id if "sale_batch_id" in sent else ex.sale_batch_id
    new_date = ex.exit_date
    target = None
    if new_batch_id:
        target = await service.get_sale_batch(db, org_id, new_batch_id)
        if new_batch_id != ex.sale_batch_id:          # moving to another sale batch: it takes that batch's dispatch date
            await ensure_writable(db, org_id, target.production_cycle_id)
            new_date = target.sold_on
    if customer_id and customer_id != ex.customer_id:
        if not (await db.execute(select(Customer.id).where(Customer.id == customer_id, Customer.organization_id == org_id))).first():
            raise service._404("Customer")
    if price <= 0 or weight <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A sale needs a weight and a price per kg")

    money_changed = (weight != old_weight or price != old_price or customer_id != ex.customer_id or new_date != ex.exit_date)
    if not money_changed:        # only the grouping / salesperson changed: nothing in the ledger depends on it
        animal_id = ex.animal_id
        ex.salesperson, ex.sale_batch_id = salesperson, new_batch_id
        await livestock_service._record_event(db, animal_id, "feedlot_sale_updated", recorded_by=user_id,
                                              data={"salesperson": salesperson, "sale_batch_id": str(new_batch_id) if new_batch_id else None,
                                                    "reason": req.reason})
        _audit(db, org_id, user_id, "feedlot.sale_updated", "feedlot_exit", ex.id, None,
               {"salesperson": salesperson, "sale_batch_id": str(new_batch_id) if new_batch_id else None, "reason": req.reason})
        await db.commit()
        return {"exit_id": str(exit_id), "animal_id": str(animal_id), "ledger": "unchanged", "amount": float(ex.amount or 0)}

    # the money changed: reverse the old sale and record the new one together, or neither
    res = await _reverse_core(db, org_id, user_id, exit_id, f"Edited: {req.reason}", kind="edited")
    animal = res["animal"]
    try:
        new_ex = await service.record_sale(db, org_id, user_id, animal, exit_date=new_date, weight=weight, price=price,
                                           sale_batch=target if new_batch_id else None, customer_id=customer_id,
                                           salesperson=salesperson)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise
    return {"exit_id": str(new_ex.id), "animal_id": str(animal.id), "ledger": res["ledger"], "amount": float(new_ex.amount)}


# ---------------------------------------------------------------------------------- sale batches
async def delete_sale_batch(db: AsyncSession, org_id: uuid.UUID, batch_id: uuid.UUID) -> None:
    b = await service.get_sale_batch(db, org_id, batch_id)
    await ensure_writable(db, org_id, b.production_cycle_id)
    n = (await db.execute(select(func.count(FeedlotExit.id)).where(FeedlotExit.sale_batch_id == b.id))).scalar_one()
    if n:
        raise HTTPException(status.HTTP_409_CONFLICT, "This sale batch has animals in it. Reverse or move them first.")
    await db.delete(b)
    await db.commit()
