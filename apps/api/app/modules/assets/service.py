import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assets.models import Asset, AssetMaintenanceRecord, AssetCounter
from app.core.events import publish
from app.modules.assets import schemas
from app.modules.assets.taxonomy import TYPES_IN_CATEGORY, category_for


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


async def update_asset(
    db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID, req: schemas.AssetUpdate,
) -> schemas.AssetOut:
    asset = await get_asset(db, org_id, asset_id)
    changes = req.model_dump(exclude_unset=True)
    new_status = changes.get("status")
    if new_status is not None and asset.status == "reserved":
        raise HTTPException(status.HTTP_409_CONFLICT, "This asset is held by a shop order - cancel or complete the order first")
    if new_status is not None and asset.status == "for_sale" and new_status != "for_sale":
        await _deactivate_listings(db, asset.id)            # no longer for sale, so it must come off the shop
    for field, value in changes.items():
        setattr(asset, field, value)
    if new_status == "disposed" and asset.disposed_on is None:
        asset.disposed_on = date.today()                    # set by hand: no sale price, so use "Dispose" to record how
    await db.commit()
    await db.refresh(asset)
    return _to_out(asset)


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
