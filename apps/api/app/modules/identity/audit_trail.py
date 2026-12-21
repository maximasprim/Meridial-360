"""One-line helper to record who changed or removed a record, and what it looked like before and after.

Writes to the existing append-only `audit_logs` table (same one the feedlot and livestock modules use). It only ADDS the row to the
caller's session; the caller commits, so the change and its audit entry are saved together or not at all.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.models import AuditLog


def jsonable(value: Any) -> Any:
    """Make a value safe for the JSONB audit columns (Decimal, date, UUID and friends become strings)."""
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    if isinstance(value, (Decimal, uuid.UUID)):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def add_audit(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None, action: str, entity_type: str,
              entity_id: uuid.UUID | None, before: dict | None = None, after: dict | None = None) -> None:
    db.add(AuditLog(organization_id=org_id, user_id=user_id, action=action, entity_type=entity_type, entity_id=entity_id,
                    previous_value=jsonable(before) if before is not None else None, new_value=jsonable(after) if after is not None else None))
