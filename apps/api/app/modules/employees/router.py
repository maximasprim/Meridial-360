import uuid
from datetime import date

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.identity.deps import require_permission
from app.modules.identity.models import User
from app.modules.employees import files, schemas, service

router = APIRouter(prefix="/api/v1/employees", tags=["employees"])


@router.get("", response_model=list[schemas.EmployeeOut])
async def list_employees(
    employment_status: str | None = Query(None),
    department: str | None = Query(None),
    assigned_farm_id: uuid.UUID | None = Query(None),
    search: str | None = Query(None),
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_employees(db, user.organization_id, employment_status, department, assigned_farm_id, search)


@router.post("", response_model=schemas.EmployeeOut, status_code=201)
async def create_employee(
    req: schemas.EmployeeCreate,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.create_employee(db, user.organization_id, req)


# Declared before "/{employee_id}" so the path is not read as an employee id.
@router.get("/login-accounts", response_model=list[schemas.LoginAccountOut])
async def list_login_accounts(
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_login_accounts(db, user.organization_id)


@router.get("/{employee_id}", response_model=schemas.EmployeeDetailOut)
async def get_employee(
    employee_id: uuid.UUID,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_employee_detail(db, user.organization_id, employee_id)


@router.patch("/{employee_id}", response_model=schemas.EmployeeOut)
async def update_employee(
    employee_id: uuid.UUID,
    req: schemas.EmployeeUpdate,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_employee(db, user.organization_id, employee_id, req)


@router.patch("/{employee_id}/status", response_model=schemas.EmployeeOut)
async def update_employment_status(
    employee_id: uuid.UUID,
    req: schemas.EmployeeStatusUpdate,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_employment_status(db, user.organization_id, employee_id, user.id, req)


@router.post("/{employee_id}/contacts", response_model=schemas.ContactOut, status_code=201)
async def add_contact(
    employee_id: uuid.UUID,
    req: schemas.ContactCreate,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Add a next of kin, emergency contact or dependant."""
    return await service.add_contact(db, user.organization_id, employee_id, req)


@router.patch("/{employee_id}/contacts/{contact_id}", response_model=schemas.ContactOut)
async def update_contact(
    employee_id: uuid.UUID,
    contact_id: uuid.UUID,
    req: schemas.ContactUpdate,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_contact(db, user.organization_id, employee_id, contact_id, req)


@router.delete("/{employee_id}/contacts/{contact_id}", status_code=204)
async def delete_contact(
    employee_id: uuid.UUID,
    contact_id: uuid.UUID,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    await service.delete_contact(db, user.organization_id, employee_id, contact_id)


@router.post("/{employee_id}/documents", response_model=schemas.DocumentOut, status_code=201)
async def add_document(
    employee_id: uuid.UUID,
    req: schemas.DocumentCreate,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Record a document (contract, ID, certificate, licence, permit) and when it expires."""
    return await service.add_document(db, user.organization_id, employee_id, req)


@router.patch("/{employee_id}/documents/{document_id}", response_model=schemas.DocumentOut)
async def update_document(
    employee_id: uuid.UUID,
    document_id: uuid.UUID,
    req: schemas.DocumentUpdate,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_document(db, user.organization_id, employee_id, document_id, req)


@router.delete("/{employee_id}/documents/{document_id}", status_code=204)
async def delete_document(
    employee_id: uuid.UUID,
    document_id: uuid.UUID,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    await service.delete_document(db, user.organization_id, employee_id, document_id)


def _private(data: bytes, content_type: str, disposition: str) -> Response:
    """A file for a signed-in HR user only: not cached by the browser or any proxy, and never sniffed into another type."""
    return Response(content=data, media_type=content_type, headers={
        "Content-Disposition": disposition, "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@router.post("/{employee_id}/documents/{document_id}/file", response_model=schemas.DocumentOut)
async def upload_document_file(
    employee_id: uuid.UUID,
    document_id: uuid.UUID,
    file: UploadFile = File(...),
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Attach (or replace) the scanned file for a document: PDF, JPEG, PNG or WebP, up to 5 MB."""
    return await files.save_document_file(db, user.organization_id, employee_id, document_id, file)


@router.get("/{employee_id}/documents/{document_id}/file")
async def download_document_file(
    employee_id: uuid.UUID,
    document_id: uuid.UUID,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    data, content_type, name = await files.get_document_file(db, user.organization_id, employee_id, document_id)
    ascii_name = name.encode("ascii", "ignore").decode() or "document"
    return _private(data, content_type, f'attachment; filename="{ascii_name}"')


@router.delete("/{employee_id}/documents/{document_id}/file", status_code=204)
async def remove_document_file(
    employee_id: uuid.UUID,
    document_id: uuid.UUID,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    await files.delete_document_file(db, user.organization_id, employee_id, document_id)


@router.put("/{employee_id}/photo")
async def upload_photo(
    employee_id: uuid.UUID,
    file: UploadFile = File(...),
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Set the employee's photo (JPEG, PNG or WebP up to 5 MB). It is resized and re-saved as a JPEG."""
    employee = await files.save_photo(db, user.organization_id, employee_id, file)
    return {"has_photo": True, "photo_updated_at": employee.photo_updated_at}


@router.get("/{employee_id}/photo")
async def get_photo(
    employee_id: uuid.UUID,
    thumb: bool = Query(False),
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    data, content_type = await files.get_photo(db, user.organization_id, employee_id, thumb)
    return _private(data, content_type, "inline")


@router.delete("/{employee_id}/photo", status_code=204)
async def remove_photo(
    employee_id: uuid.UUID,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    await files.delete_photo(db, user.organization_id, employee_id)


@router.get("/{employee_id}/shifts", response_model=list[schemas.WorkShiftOut])
async def list_shifts(
    employee_id: uuid.UUID,
    from_date: date | None = Query(None),
    to_date: date | None = Query(None),
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_shifts(db, user.organization_id, employee_id, from_date, to_date)


@router.post("/{employee_id}/shifts", response_model=schemas.WorkShiftOut, status_code=201)
async def create_shift(
    employee_id: uuid.UUID,
    req: schemas.WorkShiftCreate,
    user: User = Depends(require_permission("employees.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.create_shift(db, user.organization_id, employee_id, req)
