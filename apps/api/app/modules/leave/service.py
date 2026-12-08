"""Leave: types, requests and approval, balances, and public holidays.

Working days exclude Sundays and the organisation's public holidays (Saturdays count as working days, as on most farms).
A balance is: the yearly entitlement (pro-rated in the year someone was hired) + adjustments - approved days taken; days
waiting for approval are shown separately and also stop anyone requesting more than they have left.
"""
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.employees.models import Employee
from app.modules.leave import schemas
from app.modules.leave.models import LeaveAdjustment, LeaveRequest, LeaveType, PublicHoliday

D = Decimal
SUNDAY = 6          # date.weekday(): Monday is 0

# Starting leave types for a new organisation, following the Kenyan Employment Act's minimums. All are editable.
DEFAULT_TYPES = (
    ("Annual leave", D("21"), True, "all"),
    ("Sick leave", D("14"), True, "all"),
    ("Maternity leave", D("90"), True, "female"),
    ("Paternity leave", D("14"), True, "male"),
    ("Unpaid leave", None, False, "all"),
)
# Public holidays that fall on the same date every year. Easter and the Islamic holidays move, so they are added by hand.
KENYA_FIXED_HOLIDAYS = (
    (1, 1, "New Year's Day"), (5, 1, "Labour Day"), (6, 1, "Madaraka Day"),
    (10, 20, "Mashujaa Day"), (12, 12, "Jamhuri Day"), (12, 25, "Christmas Day"), (12, 26, "Boxing Day"),
)


def _half(x: Decimal) -> Decimal:
    return (x * 2).to_integral_value() / 2


# ---- holidays -----------------------------------------------------------------------------------------------------------

async def holiday_dates(db: AsyncSession, org_id: uuid.UUID, start: date, end: date) -> set[date]:
    rows = await db.execute(select(PublicHoliday.holiday_date).where(
        PublicHoliday.organization_id == org_id, PublicHoliday.holiday_date >= start, PublicHoliday.holiday_date <= end))
    return {r[0] for r in rows.all()}


def working_days(start: date, end: date, holidays: set[date]) -> D:
    n, d = 0, start
    while d <= end:
        if d.weekday() != SUNDAY and d not in holidays:
            n += 1
        d += timedelta(days=1)
    return D(n)


async def list_holidays(db: AsyncSession, org_id: uuid.UUID, year: int | None) -> list[PublicHoliday]:
    q = select(PublicHoliday).where(PublicHoliday.organization_id == org_id).order_by(PublicHoliday.holiday_date)
    if year:
        q = q.where(PublicHoliday.holiday_date >= date(year, 1, 1), PublicHoliday.holiday_date <= date(year, 12, 31))
    return list((await db.execute(q)).scalars().all())


async def add_holiday(db: AsyncSession, org_id: uuid.UUID, req: schemas.HolidayCreate) -> PublicHoliday:
    clash = (await db.execute(select(PublicHoliday).where(PublicHoliday.organization_id == org_id, PublicHoliday.holiday_date == req.holiday_date))).scalar_one_or_none()
    if clash:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{req.holiday_date.strftime('%d/%m/%Y')} is already listed as {clash.name}")
    holiday = PublicHoliday(organization_id=org_id, holiday_date=req.holiday_date, name=req.name.strip())
    db.add(holiday)
    await db.commit()
    await db.refresh(holiday)
    return holiday


async def delete_holiday(db: AsyncSession, org_id: uuid.UUID, holiday_id: uuid.UUID) -> None:
    holiday = (await db.execute(select(PublicHoliday).where(PublicHoliday.id == holiday_id, PublicHoliday.organization_id == org_id))).scalar_one_or_none()
    if not holiday:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Holiday not found")
    await db.delete(holiday)
    await db.commit()


async def add_fixed_holidays(db: AsyncSession, org_id: uuid.UUID, year: int) -> list[PublicHoliday]:
    existing = await holiday_dates(db, org_id, date(year, 1, 1), date(year, 12, 31))
    for month, day, name in KENYA_FIXED_HOLIDAYS:
        if date(year, month, day) not in existing:
            db.add(PublicHoliday(organization_id=org_id, holiday_date=date(year, month, day), name=name))
    await db.commit()
    return await list_holidays(db, org_id, year)


# ---- leave types --------------------------------------------------------------------------------------------------------

async def list_types(db: AsyncSession, org_id: uuid.UUID, include_inactive: bool = False) -> list[LeaveType]:
    """Lists the types, creating the starting set the first time an organisation looks."""
    any_type = (await db.execute(select(LeaveType.id).where(LeaveType.organization_id == org_id).limit(1))).first()
    if any_type is None:
        for i, (name, days, paid, applies) in enumerate(DEFAULT_TYPES):
            db.add(LeaveType(organization_id=org_id, name=name, days_per_year=days, is_paid=paid, applies_to=applies, sort_order=i))
        await db.commit()
    q = select(LeaveType).where(LeaveType.organization_id == org_id).order_by(LeaveType.sort_order, LeaveType.name)
    if not include_inactive:
        q = q.where(LeaveType.is_active.is_(True))
    return list((await db.execute(q)).scalars().all())


async def _type(db: AsyncSession, org_id: uuid.UUID, type_id: uuid.UUID) -> LeaveType:
    leave_type = (await db.execute(select(LeaveType).where(LeaveType.id == type_id, LeaveType.organization_id == org_id))).scalar_one_or_none()
    if not leave_type:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Leave type not found")
    return leave_type


async def create_type(db: AsyncSession, org_id: uuid.UUID, req: schemas.LeaveTypeCreate) -> LeaveType:
    await list_types(db, org_id)                               # make sure the starting set exists before adding to it
    if (await db.execute(select(LeaveType.id).where(LeaveType.organization_id == org_id, func.lower(LeaveType.name) == req.name.strip().lower()))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "A leave type with that name already exists")
    top = (await db.execute(select(func.coalesce(func.max(LeaveType.sort_order), 0)).where(LeaveType.organization_id == org_id))).scalar_one()
    leave_type = LeaveType(organization_id=org_id, name=req.name.strip(), days_per_year=req.days_per_year, is_paid=req.is_paid,
                           applies_to=req.applies_to, sort_order=top + 1)
    db.add(leave_type)
    await db.commit()
    await db.refresh(leave_type)
    return leave_type


async def update_type(db: AsyncSession, org_id: uuid.UUID, type_id: uuid.UUID, req: schemas.LeaveTypeUpdate) -> LeaveType:
    leave_type = await _type(db, org_id, type_id)
    for field, value in req.model_dump(exclude_unset=True).items():
        if field in ("name", "is_paid", "applies_to", "is_active") and value is None:
            continue
        setattr(leave_type, field, value.strip() if field == "name" else value)
    await db.commit()
    await db.refresh(leave_type)
    return leave_type


# ---- requests -----------------------------------------------------------------------------------------------------------

def _span_in_year(request: LeaveRequest, year: int, holidays: set[date]) -> D:
    """The part of a request's days that falls in `year` (a request over New Year is split by working days)."""
    first, last = max(request.start_date, date(year, 1, 1)), min(request.end_date, date(year, 12, 31))
    if first > last:
        return D(0)
    total = working_days(request.start_date, request.end_date, holidays)
    inside = working_days(first, last, holidays)
    if total == 0:
        return D(0)
    return _half(D(request.days) * inside / total) if inside != total else D(request.days)


def _entitlement(leave_type: LeaveType, employee: Employee, year: int) -> D:
    """The yearly allowance, pro-rated for the year the person was hired (by days from the hire date to 31 December)."""
    if leave_type.days_per_year is None:
        return D(0)
    full = D(leave_type.days_per_year)
    hired = employee.hire_date
    if hired is None or hired.year < year:
        return full
    if hired.year > year:
        return D(0)
    days_in_year = (date(year, 12, 31) - date(year, 1, 1)).days + 1
    remaining = (date(year, 12, 31) - hired).days + 1
    return _half(full * remaining / days_in_year)


def _to_out(request: LeaveRequest, employee: Employee | None, leave_type: LeaveType | None) -> schemas.LeaveRequestOut:
    return schemas.LeaveRequestOut(
        id=request.id, employee_id=request.employee_id, employee_name=employee.full_name if employee else None,
        employee_number=employee.employee_number if employee else None, leave_type_id=request.leave_type_id,
        leave_type_name=leave_type.name if leave_type else None, is_paid=leave_type.is_paid if leave_type else True,
        start_date=request.start_date, end_date=request.end_date, days=request.days, status=request.status,
        reason=request.reason, review_note=request.review_note, reviewed_at=request.reviewed_at, created_at=request.created_at,
    )


async def _balance_lines(db: AsyncSession, org_id: uuid.UUID, employees: list[Employee], year: int) -> list[schemas.EmployeeBalances]:
    types = [t for t in await list_types(db, org_id) if t.days_per_year is not None]
    if not employees or not types:
        return [schemas.EmployeeBalances(employee_id=e.id, employee_name=e.full_name, employee_number=e.employee_number, lines=[]) for e in employees]
    ids = [e.id for e in employees]
    start, end = date(year, 1, 1), date(year, 12, 31)
    holidays = await holiday_dates(db, org_id, date(year - 1, 12, 1), date(year + 1, 1, 31))
    requests = (await db.execute(select(LeaveRequest).where(
        LeaveRequest.organization_id == org_id, LeaveRequest.employee_id.in_(ids), LeaveRequest.status.in_(("approved", "pending")),
        LeaveRequest.start_date <= end, LeaveRequest.end_date >= start))).scalars().all()
    adjustments = (await db.execute(select(LeaveAdjustment).where(
        LeaveAdjustment.organization_id == org_id, LeaveAdjustment.employee_id.in_(ids), LeaveAdjustment.year == year))).scalars().all()
    taken: dict = defaultdict(lambda: D(0)); pending: dict = defaultdict(lambda: D(0)); adjusted: dict = defaultdict(lambda: D(0))
    for r in requests:
        (taken if r.status == "approved" else pending)[(r.employee_id, r.leave_type_id)] += _span_in_year(r, year, holidays)
    for a in adjustments:
        adjusted[(a.employee_id, a.leave_type_id)] += D(a.days)
    out = []
    for e in employees:
        lines = []
        for t in types:
            if t.applies_to != "all" and e.gender and e.gender != t.applies_to:
                continue                                           # e.g. maternity leave is not offered to a man
            key = (e.id, t.id)
            ent = _entitlement(t, e, year)
            lines.append(schemas.BalanceLine(
                leave_type_id=t.id, leave_type_name=t.name, entitlement=ent, adjustments=adjusted[key], taken=taken[key],
                pending=pending[key], remaining=ent + adjusted[key] - taken[key]))
        out.append(schemas.EmployeeBalances(employee_id=e.id, employee_name=e.full_name, employee_number=e.employee_number, lines=lines))
    return out


async def balances(db: AsyncSession, org_id: uuid.UUID, year: int, employee_id: uuid.UUID | None = None) -> list[schemas.EmployeeBalances]:
    q = select(Employee).where(Employee.organization_id == org_id, Employee.employment_status != "terminated").order_by(Employee.full_name)
    if employee_id:
        q = q.where(Employee.id == employee_id)
    employees = list((await db.execute(q)).scalars().all())
    if employee_id and not employees:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found")
    return await _balance_lines(db, org_id, employees, year)


async def list_requests(
    db: AsyncSession, org_id: uuid.UUID, status_filter: str | None, employee_id: uuid.UUID | None, year: int | None,
) -> list[schemas.LeaveRequestOut]:
    q = (select(LeaveRequest, Employee, LeaveType).join(Employee, Employee.id == LeaveRequest.employee_id)
         .join(LeaveType, LeaveType.id == LeaveRequest.leave_type_id).where(LeaveRequest.organization_id == org_id)
         .order_by(LeaveRequest.start_date.desc(), LeaveRequest.created_at.desc()))
    if status_filter:
        q = q.where(LeaveRequest.status == status_filter)
    if employee_id:
        q = q.where(LeaveRequest.employee_id == employee_id)
    if year:
        q = q.where(LeaveRequest.start_date <= date(year, 12, 31), LeaveRequest.end_date >= date(year, 1, 1))
    return [_to_out(r, e, t) for r, e, t in (await db.execute(q)).all()]


async def _get_request(db: AsyncSession, org_id: uuid.UUID, request_id: uuid.UUID) -> LeaveRequest:
    request = (await db.execute(select(LeaveRequest).where(LeaveRequest.id == request_id, LeaveRequest.organization_id == org_id).with_for_update())).scalar_one_or_none()
    if not request:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Leave request not found")
    return request


async def _check_enough(db: AsyncSession, org_id: uuid.UUID, employee: Employee, leave_type: LeaveType, start: date, end: date,
                        days: D, ignore_request: uuid.UUID | None = None) -> None:
    """Refuse leave that would take someone past their allowance (counting what is already approved or waiting)."""
    if leave_type.days_per_year is None:
        return
    for year in sorted({start.year, end.year}):
        holidays = await holiday_dates(db, org_id, date(year - 1, 12, 1), date(year + 1, 1, 31))
        draft = LeaveRequest(employee_id=employee.id, leave_type_id=leave_type.id, start_date=start, end_date=end, days=days)
        wanted = _span_in_year(draft, year, holidays)
        if wanted == 0:
            continue
        line = next((l for l in (await _balance_lines(db, org_id, [employee], year))[0].lines if l.leave_type_id == leave_type.id), None)
        if line is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{leave_type.name} is not available to this employee")
        other = D(0)
        if ignore_request:
            existing = await db.get(LeaveRequest, ignore_request)
            if existing and existing.status == "pending":
                other = _span_in_year(existing, year, holidays)
        available = line.remaining - line.pending + other
        if wanted > available:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"{employee.full_name} has {available:g} day{'s' if available != 1 else ''} of {leave_type.name.lower()} left in {year}, but {wanted:g} were asked for")


async def create_request(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, req: schemas.LeaveRequestCreate) -> schemas.LeaveRequestOut:
    employee = (await db.execute(select(Employee).where(Employee.id == req.employee_id, Employee.organization_id == org_id))).scalar_one_or_none()
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found")
    if employee.employment_status == "terminated":
        raise HTTPException(status.HTTP_409_CONFLICT, "A terminated employee cannot take leave")
    await list_types(db, org_id)
    leave_type = await _type(db, org_id, req.leave_type_id)
    if not leave_type.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{leave_type.name} is no longer in use")
    if leave_type.applies_to != "all" and employee.gender and employee.gender != leave_type.applies_to:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{leave_type.name} is not available to this employee")

    clash = (await db.execute(select(LeaveRequest).where(
        LeaveRequest.employee_id == employee.id, LeaveRequest.status.in_(("pending", "approved")),
        LeaveRequest.start_date <= req.end_date, LeaveRequest.end_date >= req.start_date))).scalars().first()
    if clash:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{employee.full_name} already has leave from {clash.start_date.strftime('%d/%m/%Y')} to {clash.end_date.strftime('%d/%m/%Y')}")

    holidays = await holiday_dates(db, org_id, req.start_date, req.end_date)
    counted = working_days(req.start_date, req.end_date, holidays)
    if counted == 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Those dates have no working days (Sundays and public holidays do not count)")
    days = req.days if req.days is not None else counted
    if days > counted:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"That is more than the {counted:g} working days between those dates")
    await _check_enough(db, org_id, employee, leave_type, req.start_date, req.end_date, D(days))

    request = LeaveRequest(organization_id=org_id, employee_id=employee.id, leave_type_id=leave_type.id, start_date=req.start_date,
                           end_date=req.end_date, days=days, reason=req.reason, created_by=user_id, status="pending")
    if req.approve_now:
        request.status, request.reviewed_by, request.reviewed_at = "approved", user_id, datetime.now(timezone.utc)
    db.add(request)
    await db.commit()
    await db.refresh(request)
    return _to_out(request, employee, leave_type)


async def _review(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, request_id: uuid.UUID, new_status: str, note: str | None) -> schemas.LeaveRequestOut:
    request = await _get_request(db, org_id, request_id)
    if request.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"This request is already {request.status}")
    employee = (await db.execute(select(Employee).where(Employee.id == request.employee_id))).scalar_one()
    leave_type = await _type(db, org_id, request.leave_type_id)
    if new_status == "approved":
        if employee.employment_status == "terminated":
            raise HTTPException(status.HTTP_409_CONFLICT, "A terminated employee cannot take leave")
        await _check_enough(db, org_id, employee, leave_type, request.start_date, request.end_date, D(request.days), ignore_request=request.id)
    request.status, request.reviewed_by, request.reviewed_at, request.review_note = new_status, user_id, datetime.now(timezone.utc), note
    await db.commit()
    await db.refresh(request)
    return _to_out(request, employee, leave_type)


async def approve(db, org_id, user_id, request_id, note):
    return await _review(db, org_id, user_id, request_id, "approved", note)


async def reject(db, org_id, user_id, request_id, note):
    return await _review(db, org_id, user_id, request_id, "rejected", note)


async def cancel(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, request_id: uuid.UUID, note: str | None) -> schemas.LeaveRequestOut:
    request = await _get_request(db, org_id, request_id)
    if request.status not in ("pending", "approved"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"A {request.status} request cannot be cancelled")
    if request.end_date < date.today():
        raise HTTPException(status.HTTP_409_CONFLICT, "Leave that is already over cannot be cancelled - add an adjustment instead")
    employee = (await db.execute(select(Employee).where(Employee.id == request.employee_id))).scalar_one()
    leave_type = await _type(db, org_id, request.leave_type_id)
    request.status, request.reviewed_by, request.reviewed_at, request.review_note = "cancelled", user_id, datetime.now(timezone.utc), note
    await db.commit()
    await db.refresh(request)
    return _to_out(request, employee, leave_type)


# ---- adjustments --------------------------------------------------------------------------------------------------------

async def add_adjustment(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, req: schemas.AdjustmentCreate) -> LeaveAdjustment:
    employee = (await db.execute(select(Employee.id).where(Employee.id == req.employee_id, Employee.organization_id == org_id))).first()
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found")
    leave_type = await _type(db, org_id, req.leave_type_id)
    if leave_type.days_per_year is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{leave_type.name} has no yearly allowance to adjust")
    adjustment = LeaveAdjustment(organization_id=org_id, employee_id=req.employee_id, leave_type_id=req.leave_type_id,
                                 year=req.year, days=req.days, reason=req.reason.strip(), created_by=user_id)
    db.add(adjustment)
    await db.commit()
    await db.refresh(adjustment)
    return adjustment


async def list_adjustments(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, year: int | None) -> list[LeaveAdjustment]:
    q = select(LeaveAdjustment).where(LeaveAdjustment.organization_id == org_id, LeaveAdjustment.employee_id == employee_id).order_by(LeaveAdjustment.created_at.desc())
    if year:
        q = q.where(LeaveAdjustment.year == year)
    return list((await db.execute(q)).scalars().all())


# ---- what other modules need --------------------------------------------------------------------------------------------

async def approved_leave_by_day(db: AsyncSession, org_id: uuid.UUID, start: date, end: date) -> dict[date, dict[uuid.UUID, str]]:
    """For each day in the range: who is on approved leave, and which type (for the attendance roster)."""
    rows = (await db.execute(select(LeaveRequest, LeaveType.name).join(LeaveType, LeaveType.id == LeaveRequest.leave_type_id).where(
        LeaveRequest.organization_id == org_id, LeaveRequest.status == "approved",
        LeaveRequest.start_date <= end, LeaveRequest.end_date >= start))).all()
    holidays = await holiday_dates(db, org_id, start, end)
    out: dict[date, dict[uuid.UUID, str]] = defaultdict(dict)
    for request, type_name in rows:
        d = max(request.start_date, start)
        while d <= min(request.end_date, end):
            if d.weekday() != SUNDAY and d not in holidays:
                out[d][request.employee_id] = type_name
            d += timedelta(days=1)
    return out


async def leave_days_in_month(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, year: int, month: int) -> tuple[D, D]:
    """(paid leave days, unpaid leave days) an employee has approved within a calendar month - used to value unpaid leave in payroll."""
    first = date(year, month, 1)
    last = (date(year + (month == 12), (month % 12) + 1, 1)) - timedelta(days=1)
    rows = (await db.execute(select(LeaveRequest, LeaveType.is_paid).join(LeaveType, LeaveType.id == LeaveRequest.leave_type_id).where(
        LeaveRequest.employee_id == employee_id, LeaveRequest.organization_id == org_id, LeaveRequest.status == "approved",
        LeaveRequest.start_date <= last, LeaveRequest.end_date >= first))).all()
    holidays = await holiday_dates(db, org_id, first - timedelta(days=31), last + timedelta(days=31))
    paid, unpaid = D(0), D(0)
    for request, is_paid in rows:
        total = working_days(request.start_date, request.end_date, holidays)
        inside = working_days(max(request.start_date, first), min(request.end_date, last), holidays)
        share = _half(D(request.days) * inside / total) if total and inside != total else (D(request.days) if total else D(0))
        if is_paid:
            paid += share
        else:
            unpaid += share
    return paid, unpaid
