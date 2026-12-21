import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.identity.deps import require_permission
from app.modules.identity.models import User
from app.modules.assets import schemas, service

router = APIRouter(prefix="/api/v1/assets", tags=["assets"])


@router.get("", response_model=list[schemas.AssetOut])
async def list_assets(
    asset_type: str | None = Query(None),
    category: str | None = Query(None),
    status: str | None = Query(None),
    assigned_farm_id: uuid.UUID | None = Query(None),
    search: str | None = Query(None),
    user: User = Depends(require_permission("assets.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_assets(db, user.organization_id, asset_type, status, assigned_farm_id, search, category)


@router.post("", response_model=schemas.AssetOut, status_code=201)
async def create_asset(
    req: schemas.AssetCreate,
    user: User = Depends(require_permission("assets.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.create_asset(db, user.organization_id, req, user.id)


@router.get("/{asset_id}", response_model=schemas.AssetDetailOut)
async def get_asset(
    asset_id: uuid.UUID,
    user: User = Depends(require_permission("assets.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_asset_detail(db, user.organization_id, asset_id)


@router.patch("/{asset_id}", response_model=schemas.AssetOut)
async def update_asset(
    asset_id: uuid.UUID,
    req: schemas.AssetUpdate,
    user: User = Depends(require_permission("assets.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_asset(db, user.organization_id, asset_id, req, user.id)


@router.delete("/{asset_id}", status_code=204)
async def delete_asset(
    asset_id: uuid.UUID,
    user: User = Depends(require_permission("assets.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Delete an asset entered by mistake. Refused (409, with the reason) if Finance, fuel logs, the shop or a disposal depend on it."""
    await service.delete_asset(db, user.organization_id, asset_id, user.id)
    return Response(status_code=204)


@router.post("/{asset_id}/record-purchase", response_model=schemas.AssetOut)
async def record_purchase(
    asset_id: uuid.UUID,
    user: User = Depends(require_permission("assets.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Book the asset's purchase cost to Finance as an expense. Done once; a second attempt is refused."""
    return await service.record_purchase(db, user.organization_id, asset_id, user.id)


@router.post("/{asset_id}/dispose", response_model=schemas.AssetOut)
async def dispose_asset(
    asset_id: uuid.UUID,
    req: schemas.AssetDispose,
    user: User = Depends(require_permission("assets.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Sell, scrap, donate or write off an asset. A sale books its proceeds to finance as income."""
    return await service.dispose_asset(db, user.organization_id, asset_id, req)


@router.get("/{asset_id}/maintenance", response_model=list[schemas.MaintenanceRecordOut])
async def list_maintenance_records(
    asset_id: uuid.UUID,
    user: User = Depends(require_permission("assets.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_maintenance_records(db, user.organization_id, asset_id)


@router.post("/{asset_id}/maintenance", response_model=schemas.MaintenanceRecordOut, status_code=201)
async def add_maintenance_record(
    asset_id: uuid.UUID,
    req: schemas.MaintenanceRecordCreate,
    user: User = Depends(require_permission("assets.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.add_maintenance_record(db, user.organization_id, asset_id, req)


@router.patch("/{asset_id}/maintenance/{record_id}", response_model=schemas.MaintenanceRecordOut)
async def update_maintenance_record(
    asset_id: uuid.UUID,
    record_id: uuid.UUID,
    req: schemas.MaintenanceRecordUpdate,
    user: User = Depends(require_permission("assets.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_maintenance_record(db, user.organization_id, asset_id, record_id, req, user.id)


@router.delete("/{asset_id}/maintenance/{record_id}", status_code=204)
async def delete_maintenance_record(
    asset_id: uuid.UUID,
    record_id: uuid.UUID,
    user: User = Depends(require_permission("assets.manage")),
    db: AsyncSession = Depends(get_db),
):
    await service.delete_maintenance_record(db, user.organization_id, asset_id, record_id, user.id)
    return Response(status_code=204)
