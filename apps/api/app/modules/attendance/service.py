"""Attendance: who came to work, when, and monthly totals (payroll uses them to pay daily-rate staff)."""
import calendar
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.modules.attendance import schemas
from app.modules.attendance.models import AttendanceRecord
from app.modules.employees.models import Employee, WorkShift
from app.modules.leave import service as leave_service
from app.modules.leave.models import PublicHoliday

D = Decimal
LATE_GRACE_MINUTES = 10


def _now_local() -> datetime:
    return datetime.now(ZoneInfo(get_settings().DEFAULT_TIMEZONE))


def today_local() -> date:
    return _now_local().date()


def hours_between(clock_in: time | None, clock_out: time | None) -> D | None:
    if not clock_in or not clock_out or clock_out <= clock_in:
        return None
    minutes = (clock_out.hour * 60 + clock_out.minute) - (clock_in.hour * 60 + clock_in.minute)
    return (D(minutes) / 60).quantize(D("0.01"))


def _out(record: AttendanceRecord) -> schemas.AttendanceOut:
    return schemas.AttendanceOut(
        id=record.id, employee_id=record.employee_id, work_date=record.work_date, status=record.status,
        clock_in=record.clock_in, clock_out=record.clock_out, notes=record.notes, hours_worked=hours_between(record.clock_in, record.clock_out))


def _employed_on(employee: Employee, day: date) -> bool:
    if employee.hire_date and employee.hire_date > day:
        return False
    if employee.employment_status == "terminated" and employee.termination_date and employee.termination_date < day:
        return False
    return True


async def _employee(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID) -> Employee:
    employee = (await db.execute(select(Employee).where(Employee.id == employee_id, Employee.organization_id == org_id))).scalar_one_or_none()
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found")
    return employee


async def roster(db: AsyncSession, org_id: uuid.UUID, day: date) -> schemas.Roster:
    employees = [e for e in (await db.execute(select(Employee).where(Employee.organization_id == org_id, Employee.employment_status != "terminated").order_by(Employee.full_name))).scalars().all()
                 if _employed_on(e, day)]
    records = {r.employee_id: r for r in (await db.execute(select(AttendanceRecord).where(AttendanceRecord.organization_id == org_id, AttendanceRecord.work_date == day))).scalars().all()}
    shifts = {s.employee_id: s for s in (await db.execute(select(WorkShift).where(WorkShift.shift_date == day, WorkShift.employee_id.in_([e.id for e in employees] or [uuid.uuid4()])))).scalars().all()}
    leave = (await leave_service.approved_leave_by_day(db, org_id, day, day)).get(day, {})
    holiday = (await db.execute(select(PublicHoliday.name).where(PublicHoliday.organization_id == org_id, PublicHoliday.holiday_date == day))).scalar_one_or_none()
    rows = [schemas.RosterRow(
        employee_id=e.id, employee_name=e.full_name, employee_number=e.employee_number, job_title=e.job_title, department=e.department,
        shift_start=shifts[e.id].start_time if e.id in shifts else None, shift_end=shifts[e.id].end_time if e.id in shifts else None,
        on_leave=leave.get(e.id), record=_out(records[e.id]) if e.id in records else None) for e in employees]
    return schemas.Roster(work_date=day, is_rest_day=day.weekday() == leave_service.SUNDAY or holiday is not None, holiday_name=holiday, rows=rows)


async def _upsert(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, employee: Employee, day: date, data: schemas.AttendanceIn) -> AttendanceRecord:
    if day > today_local():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Attendance cannot be recorded for a future date")
    if not _employed_on(employee, day):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{employee.full_name} was not employed on {day.strftime('%d/%m/%Y')}")
    record = (await db.execute(select(AttendanceRecord).where(AttendanceRecord.employee_id == employee.id, AttendanceRecord.work_date == day))).scalar_one_or_none()
    if record is None:
        record = AttendanceRecord(organization_id=org_id, employee_id=employee.id, work_date=day)
        db.add(record)
    record.status, record.clock_in, record.clock_out, record.notes, record.recorded_by = data.status, data.clock_in, data.clock_out, data.notes, user_id
    return record


async def set_attendance(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, employee_id: uuid.UUID, day: date, data: schemas.AttendanceIn) -> schemas.AttendanceOut:
    record = await _upsert(db, org_id, user_id, await _employee(db, org_id, employee_id), day, data)
    await db.commit()
    await db.refresh(record)
    return _out(record)


async def bulk_set(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, req: schemas.BulkIn) -> list[schemas.AttendanceOut]:
    """All or nothing: one bad row (a future date, someone not yet hired) saves none of them."""
    ids = [r.employee_id for r in req.rows]
    if len(ids) != len(set(ids)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "An employee appears twice in the list")
    employees = {e.id: e for e in (await db.execute(select(Employee).where(Employee.organization_id == org_id, Employee.id.in_(ids)))).scalars().all()}
    if len(employees) != len(ids):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "One of the employees was not found")
    records = [await _upsert(db, org_id, user_id, employees[row.employee_id], req.work_date, row) for row in req.rows]
    await db.commit()
    return [_out(r) for r in records]


async def clock(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, employee_id: uuid.UUID, direction: str) -> schemas.AttendanceOut:
    """Stamp the arrival (or the departure) with the farm's current time."""
    employee = await _employee(db, org_id, employee_id)
    now = _now_local()
    day, t = now.date(), now.time().replace(second=0, microsecond=0)
    record = (await db.execute(select(AttendanceRecord).where(AttendanceRecord.employee_id == employee.id, AttendanceRecord.work_date == day))).scalar_one_or_none()
    if direction == "in":
        if record and record.clock_in:
            raise HTTPException(status.HTTP_409_CONFLICT, f"{employee.full_name} already clocked in at {record.clock_in.strftime('%H:%M')}")
        if not _employed_on(employee, day):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{employee.full_name} was not employed today")
        shift = (await db.execute(select(WorkShift).where(WorkShift.employee_id == employee.id, WorkShift.shift_date == day))).scalars().first()
        late = bool(shift and shift.start_time and (datetime.combine(day, t) - datetime.combine(day, shift.start_time)) > timedelta(minutes=LATE_GRACE_MINUTES))
        if record is None:
            record = AttendanceRecord(organization_id=org_id, employee_id=employee.id, work_date=day)
            db.add(record)
        record.status, record.clock_in, record.recorded_by = ("late" if late else "present"), t, user_id
    else:
        if record is None or not record.clock_in:
            raise HTTPException(status.HTTP_409_CONFLICT, f"{employee.full_name} has not clocked in today")
        if record.clock_out:
            raise HTTPException(status.HTTP_409_CONFLICT, f"{employee.full_name} already clocked out at {record.clock_out.strftime('%H:%M')}")
        if t <= record.clock_in:
            raise HTTPException(status.HTTP_409_CONFLICT, "Clock-out must be after clock-in")
        record.clock_out, record.recorded_by = t, user_id
    await db.commit()
    await db.refresh(record)
    return _out(record)


async def summary(db: AsyncSession, org_id: uuid.UUID, start: date, end: date) -> list[schemas.SummaryRow]:
    if end < start or (end - start).days > 366:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose a range of up to one year")
    employees = list((await db.execute(select(Employee).where(Employee.organization_id == org_id, Employee.employment_status != "terminated").order_by(Employee.full_name))).scalars().all())
    records = (await db.execute(select(AttendanceRecord).where(AttendanceRecord.organization_id == org_id, AttendanceRecord.work_date >= start, AttendanceRecord.work_date <= end))).scalars().all()
    leave = await leave_service.approved_leave_by_day(db, org_id, start, end)
    leave_count: dict[uuid.UUID, D] = {}
    for day_map in leave.values():
        for employee_id in day_map:
            leave_count[employee_id] = leave_count.get(employee_id, D(0)) + 1
    by_emp: dict[uuid.UUID, list[AttendanceRecord]] = {}
    for r in records:
        by_emp.setdefault(r.employee_id, []).append(r)
    rows = []
    for e in employees:
        mine = by_emp.get(e.id, [])
        count = lambda s: D(sum(1 for r in mine if r.status == s))
        hours = sum((hours_between(r.clock_in, r.clock_out) or D(0) for r in mine), D(0))
        rows.append(schemas.SummaryRow(employee_id=e.id, employee_name=e.full_name, employee_number=e.employee_number, present=count("present"),
                                       late=count("late"), half_day=count("half_day"), absent=count("absent"), leave_days=leave_count.get(e.id, D(0)), hours=hours))
    return rows


async def month_days_worked(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, year: int, month: int) -> tuple[D, int]:
    """(days worked, records found) in a month: a present or late day counts 1, a half day 0.5. Payroll pays daily-rate staff from this."""
    first, last = date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    rows = (await db.execute(select(AttendanceRecord).where(AttendanceRecord.employee_id == employee_id, AttendanceRecord.organization_id == org_id,
                                                           AttendanceRecord.work_date >= first, AttendanceRecord.work_date <= last))).scalars().all()
    worked = sum((D(1) if r.status in ("present", "late") else D("0.5") if r.status == "half_day" else D(0) for r in rows), D(0))
    return worked, len(rows)
