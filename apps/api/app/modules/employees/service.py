import uuid
from datetime import date, datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.models import User
from app.modules.employees.models import (
    Employee, EmployeeContact, EmployeeDocument, EmployeeStatusEvent, WorkShift, EmployeeCounter, _STATUS_TRANSITIONS,
)
from app.modules.employees import schemas


async def _next_employee_number(db: AsyncSession, org_id: uuid.UUID) -> str:
    """Row-locked per-org counter - same mechanism as finance.InvoiceCounter /
    procurement.PurchaseOrderCounter."""
    result = await db.execute(
        select(EmployeeCounter).where(EmployeeCounter.organization_id == org_id).with_for_update()
    )
    counter = result.scalar_one_or_none()
    if not counter:
        counter = EmployeeCounter(organization_id=org_id, next_number=1)
        db.add(counter)
        await db.flush()
    number = counter.next_number
    counter.next_number += 1
    from app.modules.identity.service import get_organization
    org = await get_organization(db, org_id)
    return f"{org.employee_prefix}-{number:06d}"  # spec §60 - prefix is now org-configurable


async def _check_login_account(
    db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, employee_id: uuid.UUID | None = None,
) -> None:
    """A login account can be linked to a staff member of this organization, and to one employee only."""
    user = (await db.execute(
        select(User).where(User.id == user_id, User.organization_id == org_id)
    )).scalar_one_or_none()
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found in this organization")
    if user.customer_id is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Customer accounts can't be linked to an employee")
    clash = select(Employee.id).where(Employee.organization_id == org_id, Employee.user_id == user_id)
    if employee_id is not None:
        clash = clash.where(Employee.id != employee_id)
    if (await db.execute(clash)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "That login account is already linked to another employee")


async def _check_national_id(
    db: AsyncSession, org_id: uuid.UUID, number: str | None, employee_id: uuid.UUID | None = None,
) -> None:
    """One person, one record: refuse a national ID number that belongs to another current employee. Terminated staff do
    not count, so a returning worker is not blocked by their old record."""
    if not number:
        return
    clash = select(Employee).where(
        Employee.organization_id == org_id, Employee.national_id_number == number, Employee.employment_status != "terminated",
    )
    if employee_id is not None:
        clash = clash.where(Employee.id != employee_id)
    other = (await db.execute(clash)).scalars().first()
    if other:
        raise HTTPException(status.HTTP_409_CONFLICT, f"That ID number already belongs to {other.full_name} ({other.employee_number})")


async def _check_manager(
    db: AsyncSession, org_id: uuid.UUID, manager_id: uuid.UUID | None, employee_id: uuid.UUID | None = None,
) -> None:
    """The person someone reports to must be in the same organisation, and the chain must not loop back to the employee."""
    if manager_id is None:
        return
    if employee_id is not None and manager_id == employee_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "An employee cannot report to themselves")
    seen: set[uuid.UUID] = set()
    current: uuid.UUID | None = manager_id
    while current is not None and current not in seen:
        seen.add(current)
        boss = (await db.execute(select(Employee).where(Employee.id == current, Employee.organization_id == org_id))).scalar_one_or_none()
        if not boss:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "The person they report to was not found in this organization")
        if employee_id is not None and boss.reports_to_id == employee_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "That would make two people report to each other")
        current = boss.reports_to_id


def _check_dates(hire_date: date | None, probation_end: date | None, contract_end: date | None) -> None:
    if hire_date and contract_end and contract_end < hire_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The contract end date cannot be before the hire date")
    if hire_date and probation_end and probation_end < hire_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The probation end date cannot be before the hire date")


def profile_completeness(employee: Employee, contacts: list[EmployeeContact]) -> tuple[int, list[str]]:
    """How much of the key bio-data is filled in, and what is missing - so gaps are visible before they matter."""
    kinds = {c.contact_type for c in contacts}
    paid_ok = (
        employee.payment_method == "cash"
        or (employee.payment_method == "bank" and bool(employee.bank_account_number))
        or (employee.payment_method == "mobile_money" and bool(employee.mobile_money_number))
    )
    checks = [
        ("Phone number", bool(employee.phone)), ("National ID number", bool(employee.national_id_number)),
        ("Date of birth", employee.date_of_birth is not None), ("Gender", bool(employee.gender)),
        ("Home address", bool(employee.residential_address)), ("Job title", bool(employee.job_title)),
        ("Hire date", employee.hire_date is not None), ("Next of kin", "next_of_kin" in kinds),
        ("Emergency contact", "emergency_contact" in kinds), ("Tax PIN", bool(employee.tax_pin)),
        ("How they are paid", paid_ok),
    ]
    done = sum(1 for _label, ok in checks if ok)
    return round(100 * done / len(checks)), [label for label, ok in checks if not ok]


async def list_login_accounts(db: AsyncSession, org_id: uuid.UUID) -> list[schemas.LoginAccountOut]:
    """Every staff login (customer-portal accounts excluded) with the employee it is linked to, if any."""
    rows = await db.execute(
        select(User, Employee.id, Employee.employee_number)
        .outerjoin(Employee, (Employee.user_id == User.id) & (Employee.organization_id == org_id))
        .where(User.organization_id == org_id, User.customer_id.is_(None))
        .order_by(User.full_name)
    )
    return [
        schemas.LoginAccountOut(
            id=u.id, full_name=u.full_name, email=u.email, is_active=u.is_active,
            employee_id=emp_id, employee_number=emp_number,
        )
        for u, emp_id, emp_number in rows.all()
    ]


async def create_employee(db: AsyncSession, org_id: uuid.UUID, req: schemas.EmployeeCreate) -> Employee:
    if req.user_id is not None:
        await _check_login_account(db, org_id, req.user_id)

    await _check_national_id(db, org_id, req.national_id_number)
    await _check_manager(db, org_id, req.reports_to_id)
    _check_dates(req.hire_date, req.probation_end_date, req.contract_end_date)

    employee_number = await _next_employee_number(db, org_id)
    employee = Employee(organization_id=org_id, employee_number=employee_number, **req.model_dump())
    db.add(employee)
    await db.commit()
    await db.refresh(employee)
    return employee


async def get_employee(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID) -> Employee:
    result = await db.execute(
        select(Employee).where(Employee.id == employee_id, Employee.organization_id == org_id)
    )
    employee = result.scalar_one_or_none()
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found")
    return employee


async def get_employee_detail(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID) -> schemas.EmployeeDetailOut:
    employee = await get_employee(db, org_id, employee_id)
    history = await db.execute(
        select(EmployeeStatusEvent)
        .where(EmployeeStatusEvent.employee_id == employee_id)
        .order_by(EmployeeStatusEvent.changed_at)
    )
    contacts = list((await db.execute(
        select(EmployeeContact).where(EmployeeContact.employee_id == employee_id)
        .order_by(EmployeeContact.contact_type, EmployeeContact.is_primary.desc(), EmployeeContact.created_at)
    )).scalars().all())
    documents = list((await db.execute(
        select(EmployeeDocument).where(EmployeeDocument.employee_id == employee_id)
        .order_by(EmployeeDocument.expiry_date.asc().nullslast(), EmployeeDocument.title)
    )).scalars().all())
    reports_to_name = None
    if employee.reports_to_id:
        boss = (await db.execute(select(Employee.full_name).where(Employee.id == employee.reports_to_id))).scalar_one_or_none()
        reports_to_name = boss
    percent, missing = profile_completeness(employee, contacts)
    profile = {name: getattr(employee, name) for name in schemas.EmployeeProfileFields.model_fields}
    return schemas.EmployeeDetailOut(
        **schemas.EmployeeOut.model_validate(employee).model_dump(),
        **profile,
        status_history=list(history.scalars().all()),
        contacts=[schemas.ContactOut.model_validate(c) for c in contacts],
        documents=[schemas.DocumentOut.model_validate(d) for d in documents],
        reports_to_name=reports_to_name, profile_completeness=percent, profile_missing=missing,
    )


async def list_employees(
    db: AsyncSession, org_id: uuid.UUID, employment_status: str | None = None,
    department: str | None = None, assigned_farm_id: uuid.UUID | None = None, search: str | None = None,
) -> list[Employee]:
    query = select(Employee).where(Employee.organization_id == org_id)
    if employment_status:
        query = query.where(Employee.employment_status == employment_status)
    if department:
        query = query.where(Employee.department == department)
    if assigned_farm_id:
        query = query.where(Employee.assigned_farm_id == assigned_farm_id)
    if search:
        like = f"%{search}%"
        query = query.where(
            (Employee.full_name.ilike(like))
            | (Employee.employee_number.ilike(like))
            | (Employee.phone.ilike(like))
            | (Employee.national_id_number.ilike(like))
            | (Employee.email.ilike(like))
        )
    result = await db.execute(query.order_by(Employee.full_name))
    return list(result.scalars().all())


async def update_employee(
    db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, req: schemas.EmployeeUpdate,
) -> Employee:
    employee = await get_employee(db, org_id, employee_id)
    data = req.model_dump(exclude_unset=True)
    if data.get("user_id") is not None:
        await _check_login_account(db, org_id, data["user_id"], employee.id)
    if data.get("national_id_number") and data["national_id_number"] != employee.national_id_number:
        await _check_national_id(db, org_id, data["national_id_number"], employee.id)
    if "reports_to_id" in data:
        await _check_manager(db, org_id, data["reports_to_id"], employee.id)
    _check_dates(
        data.get("hire_date", employee.hire_date),
        data.get("probation_end_date", employee.probation_end_date),
        data.get("contract_end_date", employee.contract_end_date),
    )
    for field, value in data.items():
        setattr(employee, field, value)
    await db.commit()
    await db.refresh(employee)
    return employee


async def update_employment_status(
    db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, user_id: uuid.UUID,
    req: schemas.EmployeeStatusUpdate,
) -> Employee:
    employee = await get_employee(db, org_id, employee_id)

    allowed = _STATUS_TRANSITIONS.get(employee.employment_status, set())
    if req.status == employee.employment_status:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Employee is already in that status")
    if req.status not in allowed:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot transition employee from '{employee.employment_status}' to '{req.status}'",
        )

    previous_status = employee.employment_status
    employee.employment_status = req.status
    if req.status == "terminated":
        employee.termination_date = req.effective_date or date.today()

    db.add(EmployeeStatusEvent(
        employee_id=employee.id, from_status=previous_status, to_status=req.status,
        reason=req.reason, changed_by=user_id, changed_at=datetime.now(timezone.utc),
    ))
    await db.commit()
    await db.refresh(employee)
    return employee


# ---- Next of kin, emergency contacts and dependants ------------------------------------------------------------------

def _contact_values(data: dict) -> dict:
    """The API says `relationship`; the model's attribute is `relationship_to_employee` (SQLAlchemy owns the other word)."""
    values = dict(data)
    if "relationship" in values:
        values["relationship_to_employee"] = values.pop("relationship")
    return values


async def _get_contact(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, contact_id: uuid.UUID) -> EmployeeContact:
    await get_employee(db, org_id, employee_id)  # 404s if the employee is not in this org
    contact = (await db.execute(
        select(EmployeeContact).where(EmployeeContact.id == contact_id, EmployeeContact.employee_id == employee_id)
    )).scalar_one_or_none()
    if not contact:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found")
    return contact


async def _make_primary(db: AsyncSession, employee_id: uuid.UUID, contact_type: str, keep: uuid.UUID) -> None:
    """One primary contact per type: setting one clears the flag on the others."""
    await db.execute(
        update(EmployeeContact)
        .where(EmployeeContact.employee_id == employee_id, EmployeeContact.contact_type == contact_type, EmployeeContact.id != keep)
        .values(is_primary=False)
    )


async def add_contact(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, req: schemas.ContactCreate) -> EmployeeContact:
    await get_employee(db, org_id, employee_id)
    data = req.model_dump()
    existing = (await db.execute(
        select(EmployeeContact.id).where(EmployeeContact.employee_id == employee_id, EmployeeContact.contact_type == req.contact_type).limit(1)
    )).first()
    if data["is_primary"] is None:
        data["is_primary"] = existing is None          # the first of its type is the primary one
    contact = EmployeeContact(employee_id=employee_id, **_contact_values(data))
    db.add(contact)
    await db.flush()
    if contact.is_primary:
        await _make_primary(db, employee_id, contact.contact_type, contact.id)
    await db.commit()
    await db.refresh(contact)
    return contact


async def update_contact(
    db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, contact_id: uuid.UUID, req: schemas.ContactUpdate,
) -> EmployeeContact:
    contact = await _get_contact(db, org_id, employee_id, contact_id)
    for field, value in _contact_values(req.model_dump(exclude_unset=True)).items():
        if field in ("full_name", "contact_type", "is_primary") and value is None:
            continue                                   # these cannot be cleared
        setattr(contact, field, value)
    if contact.contact_type != "dependant" and not (contact.phone or contact.alternative_phone):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A next of kin or emergency contact needs a phone number")
    await db.flush()
    if contact.is_primary:
        await _make_primary(db, employee_id, contact.contact_type, contact.id)
    await db.commit()
    await db.refresh(contact)
    return contact


async def delete_contact(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, contact_id: uuid.UUID) -> None:
    contact = await _get_contact(db, org_id, employee_id, contact_id)
    kind, was_primary = contact.contact_type, contact.is_primary
    await db.delete(contact)
    await db.flush()
    if was_primary:                                    # promote the next one so there is still a primary
        nxt = (await db.execute(
            select(EmployeeContact).where(EmployeeContact.employee_id == employee_id, EmployeeContact.contact_type == kind)
            .order_by(EmployeeContact.created_at).limit(1)
        )).scalar_one_or_none()
        if nxt:
            nxt.is_primary = True
    await db.commit()


# ---- Document register -----------------------------------------------------------------------------------------------

async def _get_document(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, document_id: uuid.UUID) -> EmployeeDocument:
    await get_employee(db, org_id, employee_id)
    document = (await db.execute(
        select(EmployeeDocument).where(EmployeeDocument.id == document_id, EmployeeDocument.employee_id == employee_id)
    )).scalar_one_or_none()
    if not document:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return document


async def add_document(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, req: schemas.DocumentCreate) -> EmployeeDocument:
    await get_employee(db, org_id, employee_id)
    document = EmployeeDocument(employee_id=employee_id, **req.model_dump())
    db.add(document)
    await db.commit()
    await db.refresh(document)
    return document


async def update_document(
    db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, document_id: uuid.UUID, req: schemas.DocumentUpdate,
) -> EmployeeDocument:
    document = await _get_document(db, org_id, employee_id, document_id)
    for field, value in req.model_dump(exclude_unset=True).items():
        if field in ("title", "document_type") and value is None:
            continue
        setattr(document, field, value)
    if document.issue_date and document.expiry_date and document.expiry_date < document.issue_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The expiry date cannot be before the issue date")
    await db.commit()
    await db.refresh(document)
    return document


async def delete_document(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, document_id: uuid.UUID) -> None:
    document = await _get_document(db, org_id, employee_id, document_id)
    await db.delete(document)
    await db.commit()


# ---- Work shifts (spec §27 "work schedules" - a lightweight rota, not full
# attendance/scheduling; see models.py docstring) ----------------------------

async def create_shift(
    db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, req: schemas.WorkShiftCreate,
) -> WorkShift:
    await get_employee(db, org_id, employee_id)  # 404s if not in this org
    shift = WorkShift(employee_id=employee_id, **req.model_dump())
    db.add(shift)
    await db.commit()
    await db.refresh(shift)
    return shift


async def list_shifts(
    db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID,
    from_date: date | None = None, to_date: date | None = None,
) -> list[WorkShift]:
    await get_employee(db, org_id, employee_id)
    query = select(WorkShift).where(WorkShift.employee_id == employee_id)
    if from_date:
        query = query.where(WorkShift.shift_date >= from_date)
    if to_date:
        query = query.where(WorkShift.shift_date <= to_date)
    result = await db.execute(query.order_by(WorkShift.shift_date))
    return list(result.scalars().all())
