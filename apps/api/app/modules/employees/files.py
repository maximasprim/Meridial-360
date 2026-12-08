"""An employee's photo and the scanned files behind their documents.

Both are kept in the database (never in a public storage bucket - these are ID cards, contracts and the like) and are
only ever returned by endpoints that require the employees.manage permission. Files are checked by their actual first
bytes, not by the name or content type the browser claims.
"""
import os
import re
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.commerce.images import InvalidImageError, MAX_UPLOAD_BYTES as MAX_PHOTO_BYTES, process_image
from app.modules.employees import service
from app.modules.employees.models import Employee, EmployeeDocument

MAX_DOCUMENT_BYTES = 5 * 1024 * 1024


def sniff_content_type(raw: bytes) -> str | None:
    """PDF, JPEG, PNG or WebP by signature; anything else is not accepted."""
    if raw.startswith(b"%PDF-"):
        return "application/pdf"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


def safe_filename(name: str | None, fallback: str) -> str:
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    base = re.sub(r"[\x00-\x1f\x7f\"]", "", base)[:200]
    return base or fallback


async def _read(upload: UploadFile, limit: int, what: str) -> bytes:
    raw = await upload.read(limit + 1)                      # never hold more than the limit (+1 to notice an overflow)
    if not raw:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The uploaded file is empty")
    if len(raw) > limit:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"That {what} is too large (the limit is {limit // (1024 * 1024)} MB)")
    return raw


# ---- documents ---------------------------------------------------------------------------------------------------------

async def _document(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, document_id: uuid.UUID) -> EmployeeDocument:
    return await service._get_document(db, org_id, employee_id, document_id)


async def save_document_file(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, document_id: uuid.UUID, upload: UploadFile) -> EmployeeDocument:
    document = await _document(db, org_id, employee_id, document_id)
    raw = await _read(upload, MAX_DOCUMENT_BYTES, "file")
    content_type = sniff_content_type(raw)
    if content_type is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload a PDF, JPEG, PNG or WebP file")
    extension = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[content_type]
    name = safe_filename(upload.filename, f"{document.title}{extension}")
    document.file_name, document.file_content_type, document.file_size = name, content_type, len(raw)
    document.file_data, document.file_uploaded_at = raw, datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(document)
    return document


async def get_document_file(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, document_id: uuid.UUID) -> tuple[bytes, str, str]:
    document = await _document(db, org_id, employee_id, document_id)
    if not document.has_file:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No file has been uploaded for this document")
    data = (await db.execute(select(EmployeeDocument.file_data).where(EmployeeDocument.id == document_id))).scalar_one()
    return data, document.file_content_type or "application/octet-stream", document.file_name or "document"


async def delete_document_file(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, document_id: uuid.UUID) -> None:
    document = await _document(db, org_id, employee_id, document_id)
    document.file_name = document.file_content_type = document.file_size = document.file_data = document.file_uploaded_at = None
    await db.commit()


# ---- photo -------------------------------------------------------------------------------------------------------------

async def save_photo(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, upload: UploadFile) -> Employee:
    employee = await service.get_employee(db, org_id, employee_id)
    raw = await _read(upload, MAX_PHOTO_BYTES, "photo")
    try:
        processed = process_image(raw)                       # checks it really is an image, fixes rotation, resizes, re-encodes as JPEG
    except InvalidImageError as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc))
    employee.photo_content_type, employee.photo_data, employee.photo_thumb = "image/jpeg", processed.data, processed.thumb
    employee.photo_updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(employee)
    return employee


async def get_photo(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID, thumb: bool) -> tuple[bytes, str]:
    employee = await service.get_employee(db, org_id, employee_id)
    if not employee.has_photo:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This employee has no photo")
    column = Employee.photo_thumb if thumb else Employee.photo_data
    data = (await db.execute(select(column).where(Employee.id == employee_id))).scalar_one()
    return data, employee.photo_content_type or "image/jpeg"


async def delete_photo(db: AsyncSession, org_id: uuid.UUID, employee_id: uuid.UUID) -> None:
    employee = await service.get_employee(db, org_id, employee_id)
    employee.photo_content_type = employee.photo_data = employee.photo_thumb = employee.photo_updated_at = None
    await db.commit()
