"""Deleting an animal that was entered by mistake ("void"), and bringing it back ("restore").

An animal is never physically deleted. Its timeline, weights and movements are append-only (database triggers reject
UPDATE and DELETE), and Finance, Commerce, Health and Breeding all point at animals, so a real DELETE would either fail
or leave the books wrong. Voiding therefore follows the system's existing "set aside, never erase" convention (weight
voids, feedlot exit reversals):

* The animal gets the terminal-but-restorable status ``voided``. ``voided`` is in INACTIVE_STATUSES, so every herd count,
  plan-limit check and feedlot guard that already ignores sold / archived animals ignores it with no further change.
  Readers that list animals without a status filter (list, search, exports, QR page ...) skip it explicitly.
* Its animal number is renamed to ``<number>~void-<id8>`` so the number is free to be entered again correctly (the
  database enforces one animal number per organization). The original number lives in the timeline event and is put
  back on restore.
* The acquisition expense that registering the animal posted to Finance is OFFSET with a negative row
  (reference_type ``animal_void``, unique per void by migration 0065), never edited or deleted - the same rule the
  feedlot module follows. Restoring posts the amount back (``animal_restore``).
* Only an animal with no real history can be voided. Anything that other records depend on (health, breeding, dairy,
  listings, orders, feedlot, stock issued to it, offspring ...) blocks it with a plain-language list of why, and the
  person is pointed to Archive / the proper reversal instead. Nothing is cascaded or removed behind their back.
  A feedlot sale entered by mistake is undone with the feedlot module's own "Remove from sale" (an offsetting reversal);
  once that is done - and the animal is taken out of its intake batch - the animal can be deleted.
* Every void and restore writes a timeline event and an audit-log entry carrying who, when and the stated reason.
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.finance.models import FinanceTransaction
from app.modules.identity.models import AuditLog
from app.modules.livestock.models import INACTIVE_STATUSES, Animal, AnimalEvent

# Statuses an animal may be voided from. Archived is included on purpose: until now "Archive" was the only way to hide a
# mistaken entry, so those animals can be cleaned up properly. Sold / transferred / deceased / culled carry meaning
# (money, a death, a removal) and for_sale / reserved have listings or reservations - none of those can be voided.
VOIDABLE_FROM = ("active", "quarantined", "missing", "archived")

VOID_REF = "animal_void"
RESTORE_REF = "animal_restore"
_SUFFIX_RE = re.compile(r"~void-[0-9a-f]{8}$")


def voided_number(original: str, animal_id: uuid.UUID) -> str:
    """The set-aside animal number (<= 64 chars, the column width). Unique because it carries part of the animal's id."""
    tail = f"~void-{animal_id.hex[:8]}"
    return original[: 64 - len(tail)] + tail


def original_number_of(animal_number: str) -> str:
    """Best-effort original number for an animal that was voided before its event could be read."""
    return _SUFFIX_RE.sub("", animal_number)


def _money(v) -> Decimal:
    return Decimal(str(v if v is not None else 0))


def _409(msg: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, msg)


async def _count(db: AsyncSession, stmt) -> int:
    return int((await db.execute(stmt)).scalar_one() or 0)


async def _lock_animal(db: AsyncSession, org_id: uuid.UUID, animal_id: uuid.UUID) -> Animal:
    """Row lock so two people (or a double click) cannot void / restore the same animal twice."""
    animal = (await db.execute(
        select(Animal).where(Animal.id == animal_id, Animal.organization_id == org_id).with_for_update()
    )).scalar_one_or_none()
    if not animal:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Animal not found")
    return animal


async def find_blockers(db: AsyncSession, org_id: uuid.UUID, animal: Animal) -> list[str]:
    """Plain-language reasons this animal cannot be voided (empty = it can). Read-only."""
    # Imported here, not at module level: these modules import livestock, and this keeps the import graph acyclic.
    from app.modules.breeding.models import BreedingRecord
    from app.modules.commerce.models import Listing, OrderItem, Reservation
    from app.modules.dairy.models import LactationCycle, MilkProductionRecord
    from app.modules.feedlot.models import FeedlotAnimal, FeedlotExit
    from app.modules.health.models import HealthRecord
    from app.modules.inventory.models import StockMovement

    aid = animal.id
    out: list[str] = []

    # A LIVE feedlot exit (sale / cull / death) blocks: money and a removal are still on the books for this animal. Once it has
    # been reversed (Feedlot > the sale batch > Remove from sale) the exit row is gone and its ledger rows are offset to zero, so
    # the leftover reversal record is just audit history and does not block - that is the "sold by mistake" way out.
    if await _count(db, select(func.count(FeedlotExit.id)).where(FeedlotExit.animal_id == aid)):
        out.append("it has a live feedlot sale / exit. If that was a mistake, undo it first: Feedlot > Batches > open the sale "
                   "batch > Remove from sale (or Reverse exit on its intake batch), then delete it")
    elif animal.status not in VOIDABLE_FROM:
        hint = {
            "for_sale": "Take it off sale first.",
            "reserved": "Cancel its reservation first.",
        }.get(animal.status, "It has left the herd and that record has to stay.")
        out.append(f"Its status is '{animal.status.replace('_', ' ')}'. {hint}")

    def add(n: int, singular: str, plural: str) -> None:
        if n:
            out.append(f"{n} {singular if n == 1 else plural}")

    add(await _count(db, select(func.count(Animal.id)).where(
        or_(Animal.dam_id == aid, Animal.sire_id == aid), Animal.status != "voided")),
        "offspring recorded under it", "offspring recorded under it")
    add(await _count(db, select(func.count(BreedingRecord.id)).where(
        or_(BreedingRecord.dam_id == aid, BreedingRecord.sire_id == aid))), "breeding record", "breeding records")
    add(await _count(db, select(func.count(HealthRecord.id)).where(HealthRecord.animal_id == aid)),
        "health record", "health records")
    add(await _count(db, select(func.count(LactationCycle.id)).where(LactationCycle.animal_id == aid)),
        "lactation cycle", "lactation cycles")
    add(await _count(db, select(func.count(MilkProductionRecord.id)).where(MilkProductionRecord.animal_id == aid)),
        "milk record", "milk records")
    add(await _count(db, select(func.count(Listing.id)).where(Listing.animal_id == aid)),
        "shop listing", "shop listings")
    add(await _count(db, select(func.count(Reservation.id)).where(Reservation.animal_id == aid)),
        "reservation", "reservations")
    add(await _count(db, select(func.count(OrderItem.id)).where(OrderItem.animal_id == aid)),
        "order line", "order lines")
    add(await _count(db, select(func.count(StockMovement.id)).where(StockMovement.animal_id == aid)),
        "feed / medicine issue recorded against it", "feed / medicine issues recorded against it")
    if await _count(db, select(func.count(FeedlotAnimal.id)).where(FeedlotAnimal.animal_id == aid)):
        out.append("it is in a feedlot intake batch (remove it from the batch first: Feedlot > the batch > Remove animals)")
    add(await _count(db, select(func.count(FinanceTransaction.id)).where(
        FinanceTransaction.organization_id == org_id, FinanceTransaction.reference_type == "animal",
        FinanceTransaction.reference_id == aid, FinanceTransaction.category != "livestock_acquisition")),
        "other cost posted to Finance against it", "other costs posted to Finance against it")
    return out


async def _acquisition_rows(db: AsyncSession, org_id: uuid.UUID, animal_id: uuid.UUID) -> list[FinanceTransaction]:
    return list((await db.execute(
        select(FinanceTransaction).where(
            FinanceTransaction.organization_id == org_id, FinanceTransaction.reference_type == "animal",
            FinanceTransaction.reference_id == animal_id, FinanceTransaction.category == "livestock_acquisition",
            FinanceTransaction.transaction_type == "expense",
        ).order_by(FinanceTransaction.created_at))).scalars())


async def void_check(db: AsyncSession, org_id: uuid.UUID, animal: Animal) -> dict:
    """What the Delete button shows before anything is changed."""
    if animal.status == "voided":
        return {"can_void": False, "blockers": ["It has already been deleted (voided)."],
                "original_animal_number": original_number_of(animal.animal_number), "acquisition_cost_to_reverse": Decimal("0")}
    blockers = await find_blockers(db, org_id, animal)
    total = sum((_money(r.amount) for r in await _acquisition_rows(db, org_id, animal.id)), Decimal("0"))
    return {"can_void": not blockers, "blockers": blockers, "original_animal_number": animal.animal_number,
            "acquisition_cost_to_reverse": max(total, Decimal("0"))}


def _audit(db: AsyncSession, org_id, user_id, action: str, animal_id, before: dict, after: dict) -> None:
    db.add(AuditLog(organization_id=org_id, user_id=user_id, action=action, entity_type="animal",
                    entity_id=animal_id, previous_value=before, new_value=after))


def _offset_row(org_id, user_id, template: FinanceTransaction, amount: Decimal, ref: str, ref_id: uuid.UUID,
                description: str) -> FinanceTransaction:
    """A ledger row that mirrors the original's category / farm / activity / cycle, so reports keep it with the original."""
    return FinanceTransaction(
        organization_id=org_id, production_cycle_id=template.production_cycle_id, transaction_type=template.transaction_type,
        category=template.category, amount=amount, transaction_date=date.today(), farm_id=template.farm_id,
        activity=template.activity, description=description[:255], reference_type=ref, reference_id=ref_id,
        created_by=user_id)


async def void_animal(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, animal_id: uuid.UUID, reason: str) -> Animal:
    from app.modules.livestock import service as livestock_service

    animal = await _lock_animal(db, org_id, animal_id)
    if animal.status == "voided":
        raise _409("This animal has already been deleted.")
    blockers = await find_blockers(db, org_id, animal)
    if blockers:
        raise _409(f"{animal.animal_number} cannot be deleted: " + "; ".join(blockers) + ".")

    original, previous_status = animal.animal_number, animal.status
    rows = await _acquisition_rows(db, org_id, animal.id)
    total = sum((_money(r.amount) for r in rows), Decimal("0"))

    event = await livestock_service._record_event(
        db, animal.id, "voided", recorded_by=user_id,
        data={"reason": reason, "original_animal_number": original, "previous_status": previous_status,
              "ledger_reversed": str(total) if total > 0 else "0"})
    await db.flush()          # the event's id is the key of the ledger row below
    try:
        if total > 0:
            db.add(_offset_row(org_id, user_id, rows[0], -total, VOID_REF, event.id,
                               f"VOID acquisition of {original} (entered by mistake): {reason}"))
        animal.animal_number = voided_number(original, animal.id)
        animal.status = "voided"
        _audit(db, org_id, user_id, "livestock.void", animal.id,
               {"animal_number": original, "status": previous_status},
               {"status": "voided", "reason": reason, "ledger_reversed": str(total) if total > 0 else "0"})
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _409("This animal's acquisition cost has already been reversed in Finance.")
    await db.refresh(animal)
    return animal


async def restore_animal(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, animal_id: uuid.UUID,
                         reason: str | None, new_number: str | None) -> Animal:
    from app.modules.livestock import service as livestock_service

    animal = await _lock_animal(db, org_id, animal_id)
    if animal.status != "voided":
        raise _409("Only a deleted (voided) animal can be restored.")
    event = (await db.execute(
        select(AnimalEvent).where(AnimalEvent.animal_id == animal.id, AnimalEvent.event_type == "voided")
        .order_by(AnimalEvent.event_at.desc(), AnimalEvent.created_at.desc()).limit(1))).scalar_one_or_none()
    data = (event.data or {}) if event else {}

    number = (new_number or data.get("original_animal_number") or original_number_of(animal.animal_number)).strip()
    if (await db.execute(select(Animal.id).where(
            Animal.organization_id == org_id, Animal.animal_number == number, Animal.id != animal.id))).first():
        raise _409(f"Animal number '{number}' is now used by another animal. Restore it with a different number.")
    previous = data.get("previous_status")
    restored = previous if previous in VOIDABLE_FROM else "active"
    if restored not in INACTIVE_STATUSES:     # an archived animal does not count towards the plan's animal limit
        from app.modules.billing.service import check_animal_limit
        await check_animal_limit(db, org_id)

    before = {"animal_number": animal.animal_number, "status": "voided"}
    try:
        if event is not None:
            void_row = (await db.execute(select(FinanceTransaction).where(
                FinanceTransaction.organization_id == org_id, FinanceTransaction.reference_type == VOID_REF,
                FinanceTransaction.reference_id == event.id))).scalar_one_or_none()
            if void_row is not None and _money(void_row.amount) < 0:
                db.add(_offset_row(org_id, user_id, void_row, -_money(void_row.amount), RESTORE_REF, event.id,
                                   f"RESTORED animal {number}: acquisition cost back on the books"))
        animal.animal_number = number
        animal.status = restored
        await livestock_service._record_event(
            db, animal.id, "restored", recorded_by=user_id,
            data={"reason": reason, "restored_status": restored, "animal_number": number})
        _audit(db, org_id, user_id, "livestock.restore", animal.id, before,
               {"animal_number": number, "status": restored, "reason": reason})
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _409("That animal number is already taken, or this restore was already applied. Please refresh and try again.")
    await db.refresh(animal)
    return animal
