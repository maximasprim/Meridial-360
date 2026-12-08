import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.identity.deps import require_permission
from app.modules.identity.models import User
from app.modules.leave import schemas, service

router = APIRouter(prefix="/api/v1/leave", tags=["leave"])
_perm = require_permission("leave.manage")


@router.get("/types", response_model=list[schemas.LeaveTypeOut])
async def list_types(include_inactive: bool = Query(False), user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.list_types(db, user.organization_id, include_inactive)


@router.post("/types", response_model=schemas.LeaveTypeOut, status_code=201)
async def create_type(req: schemas.LeaveTypeCreate, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.create_type(db, user.organization_id, req)


@router.patch("/types/{type_id}", response_model=schemas.LeaveTypeOut)
async def update_type(type_id: uuid.UUID, req: schemas.LeaveTypeUpdate, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.update_type(db, user.organization_id, type_id, req)


@router.get("/requests", response_model=list[schemas.LeaveRequestOut])
async def list_requests(
    status: str | None = Query(None, pattern="^(pending|approved|rejected|cancelled)$"),
    employee_id: uuid.UUID | None = Query(None), year: int | None = Query(None, ge=2000, le=2100),
    user: User = Depends(_perm), db: AsyncSession = Depends(get_db),
):
    return await service.list_requests(db, user.organization_id, status, employee_id, year)


@router.post("/requests", response_model=schemas.LeaveRequestOut, status_code=201)
async def create_request(req: schemas.LeaveRequestCreate, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.create_request(db, user.organization_id, user.id, req)


@router.post("/requests/{request_id}/approve", response_model=schemas.LeaveRequestOut)
async def approve(request_id: uuid.UUID, req: schemas.ReviewIn = schemas.ReviewIn(), user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.approve(db, user.organization_id, user.id, request_id, req.note)


@router.post("/requests/{request_id}/reject", response_model=schemas.LeaveRequestOut)
async def reject(request_id: uuid.UUID, req: schemas.ReviewIn = schemas.ReviewIn(), user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.reject(db, user.organization_id, user.id, request_id, req.note)


@router.post("/requests/{request_id}/cancel", response_model=schemas.LeaveRequestOut)
async def cancel(request_id: uuid.UUID, req: schemas.ReviewIn = schemas.ReviewIn(), user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.cancel(db, user.organization_id, user.id, request_id, req.note)


@router.get("/balances", response_model=list[schemas.EmployeeBalances])
async def balances(
    year: int = Query(default_factory=lambda: date.today().year, ge=2000, le=2100), employee_id: uuid.UUID | None = Query(None),
    user: User = Depends(_perm), db: AsyncSession = Depends(get_db),
):
    return await service.balances(db, user.organization_id, year, employee_id)


@router.post("/adjustments", response_model=schemas.AdjustmentOut, status_code=201)
async def add_adjustment(req: schemas.AdjustmentCreate, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.add_adjustment(db, user.organization_id, user.id, req)


@router.get("/adjustments", response_model=list[schemas.AdjustmentOut])
async def list_adjustments(
    employee_id: uuid.UUID = Query(...), year: int | None = Query(None, ge=2000, le=2100),
    user: User = Depends(_perm), db: AsyncSession = Depends(get_db),
):
    return await service.list_adjustments(db, user.organization_id, employee_id, year)


@router.get("/holidays", response_model=list[schemas.HolidayOut])
async def list_holidays(year: int | None = Query(None, ge=2000, le=2100), user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.list_holidays(db, user.organization_id, year)


@router.post("/holidays", response_model=schemas.HolidayOut, status_code=201)
async def add_holiday(req: schemas.HolidayCreate, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.add_holiday(db, user.organization_id, req)


@router.post("/holidays/kenya-fixed", response_model=list[schemas.HolidayOut])
async def add_fixed_holidays(year: int = Query(..., ge=2000, le=2100), user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    """Add the Kenyan public holidays that fall on the same date every year (not Easter or Eid, which move)."""
    return await service.add_fixed_holidays(db, user.organization_id, year)


@router.delete("/holidays/{holiday_id}", status_code=204)
async def delete_holiday(holiday_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    await service.delete_holiday(db, user.organization_id, holiday_id)
