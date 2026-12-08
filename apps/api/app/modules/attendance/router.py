import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.attendance import schemas, service
from app.modules.identity.deps import require_permission
from app.modules.identity.models import User

router = APIRouter(prefix="/api/v1/attendance", tags=["attendance"])
_perm = require_permission("attendance.manage")


@router.get("/roster", response_model=schemas.Roster)
async def roster(day: date = Query(default_factory=service.today_local, alias="date"), user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    """Everyone employed on the day, with their attendance, any approved leave and scheduled shift."""
    return await service.roster(db, user.organization_id, day)


@router.put("/{employee_id}/{work_date}", response_model=schemas.AttendanceOut)
async def set_attendance(employee_id: uuid.UUID, work_date: date, req: schemas.AttendanceIn, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.set_attendance(db, user.organization_id, user.id, employee_id, work_date, req)


@router.post("/bulk", response_model=list[schemas.AttendanceOut])
async def bulk(req: schemas.BulkIn, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    """Record a whole day in one go (for example, everyone present except two absent)."""
    return await service.bulk_set(db, user.organization_id, user.id, req)


@router.post("/{employee_id}/clock-in", response_model=schemas.AttendanceOut)
async def clock_in(employee_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.clock(db, user.organization_id, user.id, employee_id, "in")


@router.post("/{employee_id}/clock-out", response_model=schemas.AttendanceOut)
async def clock_out(employee_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.clock(db, user.organization_id, user.id, employee_id, "out")


@router.get("/summary", response_model=list[schemas.SummaryRow])
async def summary(start: date = Query(...), end: date = Query(...), user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.summary(db, user.organization_id, start, end)
