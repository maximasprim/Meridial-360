"""Payroll: monthly runs that turn attendance, leave, recurring pay items and the statutory rates into payslips.

A run is draft (editable, can be recalculated) -> approved (locked; can be re-opened) -> paid (posted to Finance as one
labour expense). Every payslip stores its figures, so an approved or paid payslip never changes when a rate or an employee does.
"""
import calendar
import csv
import io
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.attendance import service as attendance_service
from app.modules.employees.models import Employee
from app.modules.finance import schemas as finance_schemas, service as finance_service
from app.modules.identity.models import Organization
from app.modules.leave import service as leave_service
from app.modules.payroll import calc, schemas
from app.modules.payroll.models import EmployeePayItem, Payslip, PayslipAdjustment, PayrollRun, PayrollSettings

D = Decimal
ZERO = D("0.00")


def _bounds(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _label(year: int, month: int) -> str:
    return f"{calendar.month_name[month]} {year}"


# ---- settings -----------------------------------------------------------------------------------------------------------

def _is_default(row: PayrollSettings) -> bool:
    d = calc.DEFAULT_SETTINGS
    same = [D(str(getattr(row, k))) == D(str(d[k])) for k in ("personal_relief", "nssf_rate", "nssf_upper_limit", "shif_rate", "shif_minimum",
                                                              "housing_levy_rate", "housing_levy_employer_rate", "nita_levy")]
    bands = [(b.get("up_to"), D(str(b["rate"]))) for b in row.paye_bands] == [(b.get("up_to"), D(str(b["rate"]))) for b in d["paye_bands"]]
    return all(same) and bands and row.unpaid_leave_divisor == d["unpaid_leave_divisor"]


def settings_out(row: PayrollSettings) -> schemas.SettingsOut:
    return schemas.SettingsOut(
        paye_bands=[schemas.PayeBand(up_to=b.get("up_to"), rate=b["rate"]) for b in row.paye_bands], personal_relief=row.personal_relief,
        nssf_rate=row.nssf_rate, nssf_upper_limit=row.nssf_upper_limit, shif_rate=row.shif_rate, shif_minimum=row.shif_minimum,
        housing_levy_rate=row.housing_levy_rate, housing_levy_employer_rate=row.housing_levy_employer_rate, nita_levy=row.nita_levy,
        unpaid_leave_divisor=row.unpaid_leave_divisor, updated_at=row.updated_at, is_default=_is_default(row))


async def get_settings(db: AsyncSession, org_id: uuid.UUID) -> PayrollSettings:
    row = await db.get(PayrollSettings, org_id)
    if row is None:
        s = calc.DEFAULT_SETTINGS
        row = PayrollSettings(organization_id=org_id, **{k: s[k] for k in s})
        db.add(row)
        await db.commit()
        await db.refresh(row)
    return row


def rates_of(row: PayrollSettings) -> calc.Rates:
    return calc.Rates.from_settings({
        "paye_bands": row.paye_bands, "personal_relief": row.personal_relief, "nssf_rate": row.nssf_rate, "nssf_upper_limit": row.nssf_upper_limit,
        "shif_rate": row.shif_rate, "shif_minimum": row.shif_minimum, "housing_levy_rate": row.housing_levy_rate,
        "housing_levy_employer_rate": row.housing_levy_employer_rate, "nita_levy": row.nita_levy})


async def update_settings(db: AsyncSession, org_id: uuid.UUID, req: schemas.SettingsIn) -> PayrollSettings:
    bands = [{"up_to": None if b.up_to is None else float(b.up_to), "rate": float(b.rate)} for b in req.paye_bands]
    try:
        calc.validate_bands(bands)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    row = await get_settings(db, org_id)
    row.paye_bands = bands
    for field in ("personal_relief", "nssf_rate", "nssf_upper_limit", "shif_rate", "shif_minimum", "housing_levy_rate",
                  "housing_levy_employer_rate", "nita_levy", "unpaid_leave_divisor"):
        setattr(row, field, getattr(req, field))
    await db.commit()
    await db.refresh(row)
    return row


# ---- recurring pay items --------------------------------------------------------------------------------------------------

async def _employee(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID) -> Employee:
    employee = (await db.execute(select(Employee).where(Employee.id == employee_id, Employee.organization_id == org_id))).scalar_one_or_none()
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found")
    return employee


async def list_items(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID | None) -> list[EmployeePayItem]:
    q = select(EmployeePayItem).where(EmployeePayItem.organization_id == org_id).order_by(EmployeePayItem.kind, EmployeePayItem.label)
    if employee_id:
        q = q.where(EmployeePayItem.employee_id == employee_id)
    return list((await db.execute(q)).scalars().all())


async def add_item(db: AsyncSession, org_id: uuid.UUID, req: schemas.PayItemCreate) -> EmployeePayItem:
    await _employee(db, org_id, req.employee_id)
    if req.start_date and req.end_date and req.end_date < req.start_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The end date cannot be before the start date")
    item = EmployeePayItem(organization_id=org_id, employee_id=req.employee_id, kind=req.kind, label=req.label.strip(), amount=req.amount,
                           start_date=req.start_date, end_date=req.end_date)
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


async def _item(db: AsyncSession, org_id: uuid.UUID, item_id: uuid.UUID) -> EmployeePayItem:
    item = (await db.execute(select(EmployeePayItem).where(EmployeePayItem.id == item_id, EmployeePayItem.organization_id == org_id))).scalar_one_or_none()
    if not item:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pay item not found")
    return item


async def update_item(db: AsyncSession, org_id: uuid.UUID, item_id: uuid.UUID, req: schemas.PayItemUpdate) -> EmployeePayItem:
    item = await _item(db, org_id, item_id)
    for field, value in req.model_dump(exclude_unset=True).items():
        if field in ("label", "amount", "is_active") and value is None:
            continue
        setattr(item, field, value.strip() if field == "label" else value)
    if item.start_date and item.end_date and item.end_date < item.start_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The end date cannot be before the start date")
    await db.commit()
    await db.refresh(item)
    return item


async def delete_item(db: AsyncSession, org_id: uuid.UUID, item_id: uuid.UUID) -> None:
    await db.delete(await _item(db, org_id, item_id))
    await db.commit()


# ---- building a payslip -----------------------------------------------------------------------------------------------------

async def _sync_recurring(db: AsyncSession, org_id: uuid.UUID, payslip: Payslip, first: date, last: date) -> None:
    """Replace the payslip's recurring lines with the employee's active pay items that cover the period (manual lines stay)."""
    await db.execute(delete(PayslipAdjustment).where(PayslipAdjustment.payslip_id == payslip.id, PayslipAdjustment.source == "recurring"))
    items = (await db.execute(select(EmployeePayItem).where(
        EmployeePayItem.organization_id == org_id, EmployeePayItem.employee_id == payslip.employee_id, EmployeePayItem.is_active.is_(True),
        or_(EmployeePayItem.start_date.is_(None), EmployeePayItem.start_date <= last),
        or_(EmployeePayItem.end_date.is_(None), EmployeePayItem.end_date >= first)))).scalars().all()
    for it in items:
        db.add(PayslipAdjustment(payslip_id=payslip.id, kind=it.kind, label=it.label, amount=it.amount, source="recurring"))
    await db.flush()


async def _adjustments(db: AsyncSession, payslip_id: uuid.UUID) -> list[PayslipAdjustment]:
    return list((await db.execute(select(PayslipAdjustment).where(PayslipAdjustment.payslip_id == payslip_id).order_by(PayslipAdjustment.kind, PayslipAdjustment.created_at))).scalars().all())


def _destination(e: Employee) -> str | None:
    if e.payment_method == "bank":
        return " ".join(x for x in (e.bank_name, e.bank_branch, e.bank_account_number) if x) or None
    if e.payment_method == "mobile_money":
        return f"M-Pesa {e.mobile_money_number}" if e.mobile_money_number else None
    return "Cash" if e.payment_method == "cash" else None


async def _fill(db: AsyncSession, org_id: uuid.UUID, run: PayrollRun, payslip: Payslip, employee: Employee, settings: PayrollSettings, rates: calc.Rates) -> None:
    """Work out every figure on the payslip from the employee's pay, attendance, leave and the payslip's lines."""
    first, last = _bounds(run.period_year, run.period_month)
    days_in_month = (last - first).days + 1
    warnings: list[str] = []
    freq = employee.pay_frequency or "monthly"
    rate = D(str(employee.basic_pay or 0))
    paid_leave, unpaid_leave = await leave_service.leave_days_in_month(db, org_id, employee.id, run.period_year, run.period_month)

    days_paid = None
    if freq == "daily":
        worked, records = await attendance_service.month_days_worked(db, org_id, employee.id, run.period_year, run.period_month)
        days_paid = worked + paid_leave
        earned = rate * days_paid
        if records == 0 and paid_leave == 0:
            warnings.append("No attendance recorded this month")
    else:
        monthly = rate if freq == "monthly" else rate * 52 / 12
        fraction = D(1)
        if employee.hire_date and employee.hire_date > first:
            fraction = D((last - employee.hire_date).days + 1) / D(days_in_month)
            warnings.append(f"Joined {employee.hire_date.strftime('%d/%m/%Y')}: paid for part of the month")
        earned = monthly * fraction
        if unpaid_leave > 0:
            earned -= monthly * unpaid_leave / D(settings.unpaid_leave_divisor)
            warnings.append(f"{unpaid_leave:g} unpaid leave day{'s' if unpaid_leave != 1 else ''} deducted")
    earned = max(ZERO, calc.money(earned))

    lines = await _adjustments(db, payslip.id)
    other_earnings = calc.money(sum((l.amount for l in lines if l.kind == "earning"), D(0)))
    reimbursements = calc.money(sum((l.amount for l in lines if l.kind == "reimbursement"), D(0)))
    other_deductions = calc.money(sum((l.amount for l in lines if l.kind == "deduction"), D(0)))
    gross = earned + other_earnings
    st = calc.statutory(gross, rates, apply=bool(employee.statutory_deductions))
    if not employee.statutory_deductions:
        warnings.append("Statutory deductions are switched off for this employee")
    statutory_employee = st["nssf_employee"] + st["shif"] + st["housing_employee"] + st["paye"]
    total_deductions = statutory_employee + other_deductions
    net = gross + reimbursements - total_deductions
    if net < 0:
        warnings.append("Net pay is negative: deductions are more than pay")
    if employee.employment_status == "suspended":
        warnings.append("Suspended: remove from this run if they are not being paid")
    if employee.employment_status == "terminated":
        warnings.append("Left this month: check their final pay")

    payslip.employee_number, payslip.employee_name, payslip.job_title = employee.employee_number, employee.full_name, employee.job_title
    payslip.pay_frequency, payslip.payment_method, payslip.payment_destination = freq, employee.payment_method, _destination(employee)
    payslip.basic_rate, payslip.days_paid, payslip.unpaid_leave_days = rate, days_paid, unpaid_leave
    payslip.basic_earned, payslip.other_earnings, payslip.reimbursements, payslip.gross_pay = earned, other_earnings, reimbursements, gross
    payslip.nssf_employee, payslip.nssf_employer, payslip.shif = st["nssf_employee"], st["nssf_employer"], st["shif"]
    payslip.housing_levy_employee, payslip.housing_levy_employer, payslip.nita_levy = st["housing_employee"], st["housing_employer"], st["nita"]
    payslip.taxable_pay, payslip.paye, payslip.other_deductions = st["taxable_pay"], st["paye"], other_deductions
    payslip.total_deductions, payslip.net_pay = total_deductions, net
    payslip.employer_cost = gross + reimbursements + st["nssf_employer"] + st["housing_employer"] + st["nita"]
    payslip.warnings = "; ".join(warnings)[:500] or None


async def _refresh_totals(db: AsyncSession, run: PayrollRun) -> None:
    slips = (await db.execute(select(Payslip).where(Payslip.run_id == run.id))).scalars().all()
    S = lambda f: calc.money(sum((D(getattr(p, f)) for p in slips), D(0)))
    run.employee_count = len(slips)
    run.total_gross, run.total_reimbursements, run.total_other_deductions = S("gross_pay"), S("reimbursements"), S("other_deductions")
    run.total_statutory = S("nssf_employee") + S("shif") + S("housing_levy_employee") + S("paye")
    run.total_net = S("net_pay")
    run.total_employer_contributions = S("nssf_employer") + S("housing_levy_employer") + S("nita_levy")
    run.total_employer_cost = S("employer_cost")


# ---- runs -----------------------------------------------------------------------------------------------------------------------

async def _get_run(db: AsyncSession, org_id: uuid.UUID, run_id: uuid.UUID, lock: bool = False) -> PayrollRun:
    q = select(PayrollRun).where(PayrollRun.id == run_id, PayrollRun.organization_id == org_id)
    run = (await db.execute(q.with_for_update() if lock else q)).scalar_one_or_none()
    if not run:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payroll run not found")
    return run


async def list_runs(db: AsyncSession, org_id: uuid.UUID) -> list[PayrollRun]:
    return list((await db.execute(select(PayrollRun).where(PayrollRun.organization_id == org_id).order_by(PayrollRun.period_year.desc(), PayrollRun.period_month.desc()))).scalars().all())


async def run_detail(db: AsyncSession, org_id: uuid.UUID, run_id: uuid.UUID, skipped: list[schemas.SkippedEmployee] | None = None) -> schemas.RunDetail:
    run = await _get_run(db, org_id, run_id)
    slips = (await db.execute(select(Payslip).where(Payslip.run_id == run.id).order_by(Payslip.employee_name))).scalars().all()
    base = schemas.RunOut.model_validate(run).model_dump()
    return schemas.RunDetail(**base, payslips=[schemas.PayslipSummary.model_validate(p) for p in slips], skipped=skipped or [])


async def create_run(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, req: schemas.RunCreate) -> schemas.RunDetail:
    today = attendance_service.today_local()
    if (req.year, req.month) > (today.year, today.month):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{_label(req.year, req.month)} has not started yet")
    if (await db.execute(select(PayrollRun.id).where(PayrollRun.organization_id == org_id, PayrollRun.period_year == req.year, PayrollRun.period_month == req.month))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, f"A payroll run for {_label(req.year, req.month)} already exists")
    settings = await get_settings(db, org_id)
    rates = rates_of(settings)
    first, last = _bounds(req.year, req.month)

    employees = (await db.execute(select(Employee).where(
        Employee.organization_id == org_id, or_(Employee.employment_status != "terminated", Employee.termination_date >= first)).order_by(Employee.full_name))).scalars().all()
    eligible, skipped = [], []
    for e in employees:
        if e.hire_date and e.hire_date > last:
            skipped.append(schemas.SkippedEmployee(employee_id=e.id, employee_name=e.full_name, reason="Not yet hired"))
        elif not e.basic_pay or D(str(e.basic_pay)) <= 0:
            skipped.append(schemas.SkippedEmployee(employee_id=e.id, employee_name=e.full_name, reason="No basic pay set (add it under Pay & payment details)"))
        else:
            eligible.append(e)
    if not eligible:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No employee has basic pay set, so there is nobody to pay. Add pay details on the employees' pages first.")

    run = PayrollRun(organization_id=org_id, period_year=req.year, period_month=req.month, status="draft", notes=req.notes, created_by=user_id)
    db.add(run)
    await db.flush()
    for e in eligible:
        payslip = Payslip(run_id=run.id, employee_id=e.id, employee_number=e.employee_number, employee_name=e.full_name)
        db.add(payslip)
        await db.flush()
        await _sync_recurring(db, org_id, payslip, first, last)
        await _fill(db, org_id, run, payslip, e, settings, rates)
    await db.flush()
    await _refresh_totals(db, run)
    await db.commit()
    return await run_detail(db, org_id, run.id, skipped)


async def _recalculate(db: AsyncSession, org_id: uuid.UUID, run: PayrollRun, only: Payslip | None = None, refresh_recurring: bool = False) -> None:
    settings = await get_settings(db, org_id)
    rates = rates_of(settings)
    first, last = _bounds(run.period_year, run.period_month)
    slips = [only] if only else list((await db.execute(select(Payslip).where(Payslip.run_id == run.id))).scalars().all())
    for p in slips:
        employee = (await db.execute(select(Employee).where(Employee.id == p.employee_id))).scalar_one()
        if refresh_recurring:
            await _sync_recurring(db, org_id, p, first, last)
        await _fill(db, org_id, run, p, employee, settings, rates)
    await db.flush()
    await _refresh_totals(db, run)


async def recalculate_run(db: AsyncSession, org_id: uuid.UUID, run_id: uuid.UUID) -> schemas.RunDetail:
    run = await _get_run(db, org_id, run_id, lock=True)
    _need(run, "draft", "Only a draft run can be recalculated")
    await _recalculate(db, org_id, run, refresh_recurring=True)
    await db.commit()
    return await run_detail(db, org_id, run.id)


def _need(run: PayrollRun, state: str, message: str) -> None:
    if run.status != state:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{message} (this run is {run.status})")


async def delete_run(db: AsyncSession, org_id: uuid.UUID, run_id: uuid.UUID) -> None:
    run = await _get_run(db, org_id, run_id, lock=True)
    _need(run, "draft", "Only a draft run can be deleted")
    slip_ids = select(Payslip.id).where(Payslip.run_id == run.id)
    await db.execute(delete(PayslipAdjustment).where(PayslipAdjustment.payslip_id.in_(slip_ids)))
    await db.execute(delete(Payslip).where(Payslip.run_id == run.id))
    await db.delete(run)
    await db.commit()


async def approve_run(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, run_id: uuid.UUID) -> schemas.RunDetail:
    run = await _get_run(db, org_id, run_id, lock=True)
    _need(run, "draft", "Only a draft run can be approved")
    slips = (await db.execute(select(Payslip).where(Payslip.run_id == run.id))).scalars().all()
    if not slips:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "This run has no payslips")
    negative = [p.employee_name for p in slips if D(p.net_pay) < 0]
    if negative:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Net pay is negative for {', '.join(negative[:5])}. Fix or remove those payslips first.")
    await _refresh_totals(db, run)
    run.status, run.approved_by, run.approved_at = "approved", user_id, datetime.now(timezone.utc)
    await db.commit()
    return await run_detail(db, org_id, run.id)


async def reopen_run(db: AsyncSession, org_id: uuid.UUID, run_id: uuid.UUID) -> schemas.RunDetail:
    run = await _get_run(db, org_id, run_id, lock=True)
    _need(run, "approved", "Only an approved run can be re-opened")
    run.status, run.approved_by, run.approved_at = "draft", None, None
    await db.commit()
    return await run_detail(db, org_id, run.id)


async def pay_run(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, run_id: uuid.UUID) -> schemas.RunDetail:
    """Mark the run paid and record its full cost to the employer (pay + employer contributions) in Finance as one labour expense."""
    run = await _get_run(db, org_id, run_id, lock=True)
    _need(run, "approved", "Only an approved run can be marked paid")
    run.status, run.paid_at = "paid", datetime.now(timezone.utc)
    if D(run.total_employer_cost) > 0:
        txn = await finance_service.record_transaction(
            db, org_id, user_id,
            finance_schemas.FinanceTransactionCreate(
                transaction_type="expense", category="labour", amount=run.total_employer_cost, transaction_date=attendance_service.today_local(),
                description=f"Payroll {_label(run.period_year, run.period_month)} ({run.employee_count} employee{'s' if run.employee_count != 1 else ''})", activity="general"),
            reference_type="payroll", reference_id=run.id)         # commits the run's new status along with the transaction
        run.finance_transaction_id = txn.id
    await db.commit()
    return await run_detail(db, org_id, run.id)


# ---- payslips -------------------------------------------------------------------------------------------------------------------

async def _get_payslip(db: AsyncSession, org_id: uuid.UUID, payslip_id: uuid.UUID) -> tuple[Payslip, PayrollRun]:
    row = (await db.execute(select(Payslip, PayrollRun).join(PayrollRun, PayrollRun.id == Payslip.run_id).where(Payslip.id == payslip_id, PayrollRun.organization_id == org_id))).first()
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payslip not found")
    return row[0], row[1]


async def payslip_detail(db: AsyncSession, org_id: uuid.UUID, payslip_id: uuid.UUID) -> schemas.PayslipOut:
    payslip, run = await _get_payslip(db, org_id, payslip_id)
    base = schemas.PayslipSummary.model_validate(payslip).model_dump()
    extra = {f: getattr(payslip, f) for f in ("run_id", "payment_method", "payment_destination", "basic_rate", "unpaid_leave_days", "basic_earned",
                                              "other_earnings", "reimbursements", "nssf_employer", "housing_levy_employer", "nita_levy", "taxable_pay")}
    return schemas.PayslipOut(**base, **extra, period_year=run.period_year, period_month=run.period_month, run_status=run.status,
                              adjustments=[schemas.AdjustmentOut.model_validate(a) for a in await _adjustments(db, payslip.id)])


async def add_adjustment(db: AsyncSession, org_id: uuid.UUID, payslip_id: uuid.UUID, req: schemas.AdjustmentCreate) -> schemas.PayslipOut:
    payslip, run = await _get_payslip(db, org_id, payslip_id)
    run = await _get_run(db, org_id, run.id, lock=True)
    _need(run, "draft", "Lines can only be added while the run is a draft")
    db.add(PayslipAdjustment(payslip_id=payslip.id, kind=req.kind, label=req.label.strip(), amount=req.amount, source="manual"))
    await db.flush()
    await _recalculate(db, org_id, run, only=payslip)
    await db.commit()
    return await payslip_detail(db, org_id, payslip.id)


async def remove_adjustment(db: AsyncSession, org_id: uuid.UUID, payslip_id: uuid.UUID, adjustment_id: uuid.UUID) -> schemas.PayslipOut:
    payslip, run = await _get_payslip(db, org_id, payslip_id)
    run = await _get_run(db, org_id, run.id, lock=True)
    _need(run, "draft", "Lines can only be removed while the run is a draft")
    line = (await db.execute(select(PayslipAdjustment).where(PayslipAdjustment.id == adjustment_id, PayslipAdjustment.payslip_id == payslip.id))).scalar_one_or_none()
    if not line:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Line not found")
    await db.delete(line)
    await db.flush()
    await _recalculate(db, org_id, run, only=payslip)
    await db.commit()
    return await payslip_detail(db, org_id, payslip.id)


async def remove_payslip(db: AsyncSession, org_id: uuid.UUID, payslip_id: uuid.UUID) -> schemas.RunDetail:
    """Take one person out of a draft run (someone not being paid this month)."""
    payslip, run = await _get_payslip(db, org_id, payslip_id)
    run = await _get_run(db, org_id, run.id, lock=True)
    _need(run, "draft", "People can only be removed while the run is a draft")
    await db.execute(delete(PayslipAdjustment).where(PayslipAdjustment.payslip_id == payslip.id))
    await db.delete(payslip)
    await db.flush()
    await _refresh_totals(db, run)
    await db.commit()
    return await run_detail(db, org_id, run.id)


async def payslip_pdf(db: AsyncSession, org_id: uuid.UUID, payslip_id: uuid.UUID) -> tuple[bytes, str]:
    from app.modules.payroll.pdf import render_payslip_pdf
    payslip, run = await _get_payslip(db, org_id, payslip_id)
    employee = (await db.execute(select(Employee).where(Employee.id == payslip.employee_id))).scalar_one()
    org_name = (await db.execute(select(Organization.name).where(Organization.id == org_id))).scalar_one()
    data = render_payslip_pdf(payslip, await _adjustments(db, payslip.id), run, org_name, employee)
    return data, f"payslip-{payslip.employee_number}-{run.period_year}-{run.period_month:02d}.pdf"


async def export_csv(db: AsyncSession, org_id: uuid.UUID, run_id: uuid.UUID) -> tuple[str, str]:
    """The run as a spreadsheet, with the statutory numbers needed to prepare the PAYE, NSSF, SHIF and housing levy returns."""
    run = await _get_run(db, org_id, run_id)
    rows = (await db.execute(select(Payslip, Employee).join(Employee, Employee.id == Payslip.employee_id).where(Payslip.run_id == run.id).order_by(Payslip.employee_name))).all()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Employee no", "Name", "National ID", "KRA PIN", "NSSF no", "SHA/NHIF no", "Basic earned", "Other earnings", "Gross pay", "NSSF (employee)",
                "NSSF (employer)", "SHIF", "Housing levy (employee)", "Housing levy (employer)", "NITA", "Taxable pay", "PAYE", "Other deductions",
                "Reimbursements", "Net pay", "Employer cost", "Paid by", "Paid to"])
    for p, e in rows:
        w.writerow([p.employee_number, p.employee_name, e.national_id_number or "", e.tax_pin or "", e.social_security_number or "", e.health_insurance_number or "",
                    p.basic_earned, p.other_earnings, p.gross_pay, p.nssf_employee, p.nssf_employer, p.shif, p.housing_levy_employee, p.housing_levy_employer,
                    p.nita_levy, p.taxable_pay, p.paye, p.other_deductions, p.reimbursements, p.net_pay, p.employer_cost, p.payment_method or "", p.payment_destination or ""])
    return out.getvalue(), f"payroll-{run.period_year}-{run.period_month:02d}.csv"
