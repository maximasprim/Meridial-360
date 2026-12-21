import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assets.models import Asset, AssetMaintenanceRecord, AssetCounter
from app.core.events import publish
from app.modules.assets import schemas
from app.modules.assets.taxonomy import TYPES_IN_CATEGORY, category_for
from app.modules.identity.audit_trail import add_audit


async def _next_asset_number(db: AsyncSession, org_id: uuid.UUID) -> str:
    """Row-locked per-org counter - same mechanism as every other counter in
    this codebase (finance.InvoiceCounter, procurement.PurchaseOrderCounter,
    employees.EmployeeCounter)."""
    result = await db.execute(
        select(AssetCounter).where(AssetCounter.organization_id == org_id).with_for_update()
    )
    counter = result.scalar_one_or_none()
    if not counter:
        counter = AssetCounter(organization_id=org_id, next_number=1)
        db.add(counter)
        await db.flush()
    number = counter.next_number
    counter.next_number += 1
    from app.modules.identity.service import get_organization
    org = await get_organization(db, org_id)
    return f"{org.asset_prefix}-{number:06d}"  # spec §60 - prefix is now org-configurable


def depreciated_value(asset: Asset, as_of: date | None = None) -> Decimal | None:
    """Straight-line depreciation (spec §15). Returns None when there isn't
    enough information to compute one (no acquisition cost, or depreciation
    inputs deliberately left unset - see models.py's Asset docstring), in
    which case the caller falls back to acquisition_cost as current_value.

    current_value = acquisition_cost
                    - (acquisition_cost - salvage_value) * min(years_elapsed, useful_life_years) / useful_life_years

    Floored at salvage_value; never negative, never above acquisition_cost.
    """
    if asset.acquisition_cost is None or asset.useful_life_years is None or asset.acquisition_date is None:
        return None
    salvage = asset.salvage_value if asset.salvage_value is not None else Decimal("0")
    today = as_of or date.today()
    years_elapsed = Decimal(str((today - asset.acquisition_date).days)) / Decimal("365.25")
    years_elapsed = max(Decimal("0"), min(years_elapsed, Decimal(asset.useful_life_years)))

    depreciable_base = Decimal(str(asset.acquisition_cost)) - Decimal(str(salvage))
    depreciation = depreciable_base * years_elapsed / Decimal(asset.useful_life_years)
    value = Decimal(str(asset.acquisition_cost)) - depreciation
    return value.quantize(Decimal("0.01"))


def book_value_on(asset: Asset, on: date) -> Decimal | None:
    """What the asset was worth on a given day: depreciated value, or its purchase cost when it is not depreciated."""
    value = depreciated_value(asset, on)
    if value is None and asset.acquisition_cost is not None:
        value = Decimal(str(asset.acquisition_cost)).quantize(Decimal("0.01"))
    return value


def apply_disposal(asset: Asset, *, method: str, on: date, proceeds: Decimal | None, notes: str | None) -> None:
    """Marks the asset disposed and records how, when, for how much and what it was worth. Changes the object only - the
    caller commits (and decides whether anything is booked to finance)."""
    asset.status = "disposed"
    asset.disposed_on = on
    asset.disposal_method = method
    asset.disposal_proceeds = proceeds if proceeds else None
    asset.disposal_book_value = book_value_on(asset, on)
    asset.disposal_notes = notes


def _to_out(asset: Asset) -> schemas.AssetOut:
    gain_loss = None
    if asset.disposed_on is not None and asset.disposal_book_value is not None:
        gain_loss = (Decimal(str(asset.disposal_proceeds or 0)) - Decimal(str(asset.disposal_book_value))).quantize(Decimal("0.01"))
    current_value = depreciated_value(asset)
    if current_value is None and asset.acquisition_cost is not None:
        current_value = Decimal(str(asset.acquisition_cost))
    total_maintenance_cost = sum(
        (Decimal(str(r.cost)) for r in asset.maintenance_records if r.cost is not None), Decimal("0")
    ).quantize(Decimal("0.01"))
    return schemas.AssetOut(
        id=asset.id, organization_id=asset.organization_id, asset_number=asset.asset_number,
        name=asset.name, asset_type=asset.asset_type, category=category_for(asset.asset_type),
        serial_number=asset.serial_number,
        status=asset.status, condition=asset.condition,
        acquisition_date=asset.acquisition_date, acquisition_cost=asset.acquisition_cost,
        useful_life_years=asset.useful_life_years, salvage_value=asset.salvage_value,
        warranty_expiry=asset.warranty_expiry, assigned_farm_id=asset.assigned_farm_id,
        assigned_location_id=asset.assigned_location_id, supplier_id=asset.supplier_id,
        notes=asset.notes, created_at=asset.created_at,
        current_value=current_value, total_maintenance_cost=total_maintenance_cost,
        disposed_on=asset.disposed_on, disposal_method=asset.disposal_method, disposal_proceeds=asset.disposal_proceeds,
        disposal_book_value=asset.disposal_book_value, disposal_gain_loss=gain_loss, disposal_notes=asset.disposal_notes,
        purchase_recorded_at=asset.purchase_recorded_at, purchase_recorded_amount=asset.purchase_recorded_amount,
    )


def _book_purchase(db: AsyncSession, org_id: uuid.UUID, asset: Asset, user_id: uuid.UUID | None) -> None:
    """Book what the asset cost as an Equipment expense in Finance, in the caller's transaction, and remember that it was done
    so it cannot be booked twice. (The purchase cost never reached Finance on its own before; gain or loss on a later sale stays on the asset.)"""
    from app.modules.finance.models import FinanceTransaction
    if asset.purchase_recorded_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This purchase is already recorded in Finance")
    if asset.acquisition_cost is None or Decimal(str(asset.acquisition_cost)) <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Enter the acquisition cost before recording the purchase in Finance")
    amount = Decimal(str(asset.acquisition_cost)).quantize(Decimal("0.01"))
    db.add(FinanceTransaction(
        organization_id=org_id, transaction_type="expense", category="equipment", amount=amount, transaction_date=asset.acquisition_date or date.today(),
        description=f"Purchase of asset {asset.asset_number} - {asset.name}"[:255], reference_type="asset", reference_id=asset.id,
        farm_id=asset.assigned_farm_id, activity="general", created_by=user_id))
    asset.purchase_recorded_at, asset.purchase_recorded_amount = datetime.now(timezone.utc), amount


async def create_asset(db: AsyncSession, org_id: uuid.UUID, req: schemas.AssetCreate, user_id: uuid.UUID | None = None) -> schemas.AssetOut:
    if req.record_in_finance and (req.acquisition_cost is None or req.acquisition_cost <= 0):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Enter the acquisition cost to record the purchase in Finance")
    asset_number = await _next_asset_number(db, org_id)
    asset = Asset(organization_id=org_id, asset_number=asset_number, **req.model_dump(exclude={"record_in_finance"}))
    db.add(asset)
    await db.flush()                                      # the asset needs its id before Finance can point at it
    if req.record_in_finance:
        _book_purchase(db, org_id, asset, user_id)
    await db.commit()
    await db.refresh(asset)
    return _to_out(asset)


async def get_asset(db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID) -> Asset:
    result = await db.execute(select(Asset).where(Asset.id == asset_id, Asset.organization_id == org_id))
    asset = result.scalar_one_or_none()
    if not asset:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Asset not found")
    return asset


async def get_asset_detail(db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID) -> schemas.AssetDetailOut:
    asset = await get_asset(db, org_id, asset_id)
    base = _to_out(asset)
    return schemas.AssetDetailOut(**base.model_dump(), maintenance_records=list(asset.maintenance_records))


async def list_assets(
    db: AsyncSession, org_id: uuid.UUID, asset_type: str | None = None,
    status_filter: str | None = None, assigned_farm_id: uuid.UUID | None = None, search: str | None = None,
    category: str | None = None,
) -> list[schemas.AssetOut]:
    query = select(Asset).where(Asset.organization_id == org_id)
    if asset_type:
        query = query.where(Asset.asset_type == asset_type)
    if category:
        query = query.where(Asset.asset_type.in_(TYPES_IN_CATEGORY.get(category, ())))
    if status_filter:
        query = query.where(Asset.status == status_filter)
    if assigned_farm_id:
        query = query.where(Asset.assigned_farm_id == assigned_farm_id)
    if search:
        like = f"%{search}%"
        query = query.where((Asset.name.ilike(like)) | (Asset.asset_number.ilike(like)) | (Asset.serial_number.ilike(like)))
    result = await db.execute(query.order_by(Asset.name))
    return [_to_out(a) for a in result.scalars().all()]


# What the asset's cost, dates and depreciation settings feed: the books' depreciation, and (once sold) the gain or loss.
_FINANCIAL_FIELDS = ("acquisition_cost", "acquisition_date", "useful_life_years", "salvage_value")
# What the ledger entry for the purchase was written from: it cannot be altered, so these stop moving once it exists.
_BOOKED_FIELDS = ("acquisition_cost", "acquisition_date")


def _same(old, new) -> bool:
    if old is None or new is None:
        return old is None and new is None
    if isinstance(old, (int, float, Decimal)) or isinstance(new, (int, float, Decimal)):
        return Decimal(str(old)) == Decimal(str(new))
    return old == new


async def _purchase_is_in_finance(db: AsyncSession, org_id: uuid.UUID, asset: Asset) -> bool:
    """True once the asset's cost is part of the ledger - by its own 'record purchase', or linked from another expense."""
    from app.modules.finance.asset_capital import asset_has_capital_links
    from app.modules.finance.models import FinanceTransaction
    if asset.purchase_recorded_at is not None:
        return True
    if await asset_has_capital_links(db, org_id, asset.id):
        return True
    return (await db.execute(select(func.count()).select_from(FinanceTransaction).where(
        FinanceTransaction.organization_id == org_id, FinanceTransaction.reference_type == "asset",
        FinanceTransaction.reference_id == asset.id))).scalar_one() > 0


async def _ensure_references_belong_to_org(db: AsyncSession, org_id: uuid.UUID, changes: dict) -> None:
    """A farm, location or supplier picked for an asset must be this organisation's own."""
    from app.modules.farm.models import Branch, Farm, Location
    from app.modules.procurement.models import Supplier
    if changes.get("assigned_farm_id") is not None:
        if (await db.execute(select(Farm.id).where(Farm.id == changes["assigned_farm_id"], Farm.organization_id == org_id))).first() is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Farm not found")
    if changes.get("assigned_location_id") is not None:
        found = (await db.execute(select(Location.id).join(Branch, Branch.id == Location.branch_id).join(Farm, Farm.id == Branch.farm_id)
                                  .where(Location.id == changes["assigned_location_id"], Farm.organization_id == org_id))).first()
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Location not found")
    if changes.get("supplier_id") is not None:
        if (await db.execute(select(Supplier.id).where(Supplier.id == changes["supplier_id"], Supplier.organization_id == org_id))).first() is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Supplier not found")


async def update_asset(
    db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID, req: schemas.AssetUpdate, user_id: uuid.UUID | None = None,
) -> schemas.AssetOut:
    asset = (await db.execute(select(Asset).where(Asset.id == asset_id, Asset.organization_id == org_id).with_for_update())).scalar_one_or_none()
    if not asset:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Asset not found")
    changes = req.model_dump(exclude_unset=True)
    new_status = changes.get("status")
    if new_status is not None and asset.status == "reserved":
        raise HTTPException(status.HTTP_409_CONFLICT, "This asset is held by a shop order - cancel or complete the order first")
    changed = {f: v for f, v in changes.items() if not _same(getattr(asset, f), v)}

    # ---- guards -------------------------------------------------------------------------------------------------
    if asset.status == "disposed" and any(f in changed for f in _FINANCIAL_FIELDS):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "This asset has been disposed of, so its cost, acquisition date and depreciation settings are frozen - "
                            "the gain or loss on the disposal was worked out from them")
    if any(f in changed for f in _BOOKED_FIELDS) and await _purchase_is_in_finance(db, org_id, asset):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "This asset's purchase is already in Finance, and the ledger cannot be altered, so its acquisition cost and "
                            "date are locked. You can still change the useful life and salvage value")
    if "asset_number" in changed:
        taken = (await db.execute(select(func.count()).select_from(Asset).where(
            Asset.organization_id == org_id, func.lower(Asset.asset_number) == changed["asset_number"].lower(), Asset.id != asset.id))).scalar_one()
        if taken:
            raise HTTPException(status.HTTP_409_CONFLICT, f"Another asset already has the number {changed['asset_number']}")
    await _ensure_references_belong_to_org(db, org_id, changed)

    # ---- apply --------------------------------------------------------------------------------------------------
    before = {f: getattr(asset, f) for f in changed}
    if new_status is not None and asset.status == "for_sale" and new_status != "for_sale":
        await _deactivate_listings(db, asset.id)            # no longer for sale, so it must come off the shop
    for field, value in changed.items():
        setattr(asset, field, value)
    if new_status == "disposed" and asset.disposed_on is None:
        asset.disposed_on = date.today()                    # set by hand: no sale price, so use "Dispose" to record how
    if changed:
        add_audit(db, org_id, user_id, "asset.update", "asset", asset.id, before, {f: getattr(asset, f) for f in changed})
    await db.commit()
    await db.refresh(asset)
    return _to_out(asset)


async def delete_asset(db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID, user_id: uuid.UUID | None = None) -> None:
    """Remove an asset entered by mistake or never used. Refused while anything else depends on it: its purchase or sale in
    Finance (the ledger is permanent), fuel logs, shop listings or orders, or a disposal on record."""
    from app.modules.commerce.models import Listing, OrderItem
    from app.modules.finance.models import FinanceAssetLink
    from app.modules.fuel.models import FuelLog

    asset = (await db.execute(select(Asset).where(Asset.id == asset_id, Asset.organization_id == org_id).with_for_update())).scalar_one_or_none()
    if not asset:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Asset not found")
    if asset.status == "reserved":
        raise HTTPException(status.HTTP_409_CONFLICT, "This asset is held by a shop order - cancel or complete the order first")
    if asset.status == "disposed" or asset.disposed_on is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "A disposed asset stays on file as history, so it cannot be deleted")
    if await _purchase_is_in_finance(db, org_id, asset):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "This asset's purchase is in Finance, and the ledger is permanent, so the asset cannot be deleted. "
                            "If it is no longer owned, use Dispose instead")
    if (await db.execute(select(func.count()).select_from(FinanceAssetLink).where(FinanceAssetLink.asset_id == asset.id))).scalar_one():
        raise HTTPException(status.HTTP_409_CONFLICT, "Finance expenses have been linked to this asset, so it cannot be deleted. Use Dispose instead")
    fuel = (await db.execute(select(func.count()).select_from(FuelLog).where(FuelLog.asset_id == asset.id))).scalar_one()
    if fuel:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{fuel} fuel log(s) are recorded against this asset, so it cannot be deleted")
    shop = ((await db.execute(select(func.count()).select_from(Listing).where(Listing.asset_id == asset.id))).scalar_one()
            + (await db.execute(select(func.count()).select_from(OrderItem).where(OrderItem.asset_id == asset.id))).scalar_one())
    if shop:
        raise HTTPException(status.HTTP_409_CONFLICT, "This asset has been offered or ordered through the shop, so it is kept on file and cannot be deleted")

    snapshot = _to_out(asset).model_dump(mode="json")
    snapshot["maintenance_records"] = [
        {"type": r.maintenance_type, "date": r.maintenance_date.isoformat(), "description": r.description,
         "cost": str(r.cost) if r.cost is not None else None, "performed_by": r.performed_by} for r in asset.maintenance_records]
    add_audit(db, org_id, user_id, "asset.delete", "asset", asset.id, before=snapshot)
    await db.delete(asset)                                   # its maintenance log goes with it (the snapshot above keeps a copy)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Other records still depend on this asset, so it cannot be deleted")


async def _deactivate_listings(db: AsyncSession, asset_id: uuid.UUID) -> None:
    """Take any shop listing for this asset offline."""
    from app.modules.commerce.models import Listing
    await db.execute(update(Listing).where(Listing.asset_id == asset_id, Listing.is_active.is_(True)).values(is_active=False))


async def record_purchase(db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID, user_id: uuid.UUID | None) -> schemas.AssetOut:
    """For an asset that was entered without recording its purchase: book it to Finance now, once."""
    asset = (await db.execute(select(Asset).where(Asset.id == asset_id, Asset.organization_id == org_id).with_for_update())).scalar_one_or_none()
    if not asset:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Asset not found")
    from app.modules.finance.asset_capital import asset_has_capital_links
    if await asset_has_capital_links(db, org_id, asset_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "This asset's cost is already linked to an expense in Finance - recording the purchase again would count it twice")
    _book_purchase(db, org_id, asset, user_id)
    await db.commit()
    await db.refresh(asset)
    return _to_out(asset)


async def dispose_asset(
    db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID, req: schemas.AssetDispose,
) -> schemas.AssetOut:
    """Retire an asset and, for a sale, book the proceeds as income (event AssetDisposed -> finance.handlers)."""
    asset = await get_asset(db, org_id, asset_id)
    if asset.status == "disposed":
        raise HTTPException(status.HTTP_409_CONFLICT, "This asset has already been disposed of")
    if asset.status == "reserved":
        raise HTTPException(status.HTTP_409_CONFLICT, "This asset is held by a shop order - cancel or complete the order first")
    on = req.disposed_on or date.today()
    if on > date.today():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The disposal date cannot be in the future")
    if asset.acquisition_date and on < asset.acquisition_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The disposal date cannot be before the acquisition date")
    apply_disposal(asset, method=req.method, on=on, proceeds=req.proceeds, notes=req.notes)
    await _deactivate_listings(db, asset.id)
    await db.commit()
    await db.refresh(asset)
    if req.method == "sold" and req.proceeds:
        await publish("AssetDisposed", {
            "organization_id": str(org_id), "asset_id": str(asset.id), "asset_number": asset.asset_number, "name": asset.name,
            "proceeds": str(req.proceeds), "disposed_on": on.isoformat(),
            "farm_id": str(asset.assigned_farm_id) if asset.assigned_farm_id else None,
        })
    return _to_out(asset)


async def add_maintenance_record(
    db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID, req: schemas.MaintenanceRecordCreate,
) -> AssetMaintenanceRecord:
    asset = await get_asset(db, org_id, asset_id)  # 404s if not in this org
    record = AssetMaintenanceRecord(asset_id=asset.id, **req.model_dump())
    db.add(record)
    # A record of type 'repair' or 'service' implies the asset was just
    # worked on - nudge status back to in_use if it had been flagged
    # under_maintenance, mirroring how commerce/livestock status changes are
    # a side effect of the real-world event, not a separate manual step.
    if asset.status == "under_maintenance" and req.maintenance_type in ("service", "repair"):
        asset.status = "in_use"
    await db.commit()
    await db.refresh(record)
    return record


async def list_maintenance_records(
    db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID,
) -> list[AssetMaintenanceRecord]:
    asset = await get_asset(db, org_id, asset_id)
    return list(asset.maintenance_records)


async def _get_maintenance_record(db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID, record_id: uuid.UUID) -> AssetMaintenanceRecord:
    asset = await get_asset(db, org_id, asset_id)  # 404s if not in this org
    record = (await db.execute(select(AssetMaintenanceRecord).where(
        AssetMaintenanceRecord.id == record_id, AssetMaintenanceRecord.asset_id == asset.id))).scalar_one_or_none()
    if not record:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Maintenance record not found")
    return record


async def update_maintenance_record(
    db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID, record_id: uuid.UUID,
    req: schemas.MaintenanceRecordUpdate, user_id: uuid.UUID | None = None,
) -> AssetMaintenanceRecord:
    record = await _get_maintenance_record(db, org_id, asset_id, record_id)
    changed = {f: v for f, v in req.model_dump(exclude_unset=True).items() if not _same(getattr(record, f), v)}
    if changed:
        before = {f: getattr(record, f) for f in changed}
        for field, value in changed.items():
            setattr(record, field, value)
        add_audit(db, org_id, user_id, "asset.maintenance.update", "asset_maintenance_record", record.id, before, changed)
    await db.commit()
    await db.refresh(record)
    return record


async def delete_maintenance_record(
    db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID, record_id: uuid.UUID, user_id: uuid.UUID | None = None,
) -> None:
    record = await _get_maintenance_record(db, org_id, asset_id, record_id)
    add_audit(db, org_id, user_id, "asset.maintenance.delete", "asset_maintenance_record", record.id, before={
        "asset_id": record.asset_id, "type": record.maintenance_type, "date": record.maintenance_date, "description": record.description,
        "cost": record.cost, "performed_by": record.performed_by, "next_due_date": record.next_due_date})
    await db.delete(record)
    await db.commit()
