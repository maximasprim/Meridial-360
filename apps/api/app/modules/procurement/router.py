import uuid

from fastapi import APIRouter, Depends, Query, Response, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.identity.deps import require_permission
from app.modules.identity.models import User
from app.modules.procurement import reversal, schemas, service
from app.modules.cycles.deps import CycleSel, cycle_filter

router = APIRouter(prefix="/api/v1/procurement", tags=["procurement"])


# ---- Suppliers -------------------------------------------------------------

@router.get("/suppliers", response_model=list[schemas.SupplierOut])
async def list_suppliers(
    is_active: bool | None = Query(None),
    search: str | None = Query(None),
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_suppliers(db, user.organization_id, is_active, search)


@router.post("/suppliers", response_model=schemas.SupplierOut, status_code=201)
async def create_supplier(
    req: schemas.SupplierCreate,
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.create_supplier(db, user.organization_id, req)


@router.get("/suppliers/{supplier_id}", response_model=schemas.SupplierOut)
async def get_supplier(
    supplier_id: uuid.UUID,
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_supplier(db, user.organization_id, supplier_id)


@router.patch("/suppliers/{supplier_id}", response_model=schemas.SupplierOut)
async def update_supplier(
    supplier_id: uuid.UUID,
    req: schemas.SupplierUpdate,
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_supplier(db, user.organization_id, supplier_id, req, user.id)


@router.delete("/suppliers/{supplier_id}", status_code=204)
async def delete_supplier(
    supplier_id: uuid.UUID,
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Delete a supplier that was never used. Refused (409) once it has purchase orders or assets - mark it inactive instead."""
    await service.delete_supplier(db, user.organization_id, supplier_id, user.id)
    return Response(status_code=204)


# ---- Purchase orders --------------------------------------------------------

@router.get("/purchase-orders", response_model=list[schemas.PurchaseOrderOut])
async def list_purchase_orders(
    status: str | None = Query(None),
    supplier_id: uuid.UUID | None = Query(None),
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
    cycle: CycleSel | None = Depends(cycle_filter),
):
    return await service.list_purchase_orders(db, user.organization_id, status, supplier_id, cycle)


@router.post("/purchase-orders", response_model=schemas.PurchaseOrderOut, status_code=201)
async def create_purchase_order(
    req: schemas.PurchaseOrderCreate,
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.create_purchase_order(db, user.organization_id, user.id, req)


@router.get("/purchase-orders/{po_id}", response_model=schemas.PurchaseOrderDetailOut)
async def get_purchase_order(
    po_id: uuid.UUID,
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_purchase_order_detail(db, user.organization_id, po_id)


@router.post("/purchase-orders/{po_id}/record-in-finance", response_model=schemas.PurchaseOrderOut)
async def record_in_finance(
    po_id: uuid.UUID,
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Book a paid order's non-stock lines to Finance (for an order paid before this was automatic). Only ever done once."""
    return await service.record_in_finance(db, user.organization_id, po_id, user.id)


@router.patch("/purchase-orders/{po_id}/status", response_model=schemas.PurchaseOrderOut)
async def update_purchase_order_status(
    po_id: uuid.UUID,
    req: schemas.PurchaseOrderStatusUpdate,
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_status(db, user.organization_id, po_id, user.id, req)


@router.patch("/purchase-orders/{po_id}", response_model=schemas.PurchaseOrderOut)
async def update_purchase_order(
    po_id: uuid.UUID,
    req: schemas.PurchaseOrderUpdate,
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Correct an order. Lines, supplier and number only until goods are received; notes and dates any time; payment details once paid."""
    return await service.update_purchase_order(db, user.organization_id, po_id, user.id, req)


@router.delete("/purchase-orders/{po_id}", status_code=204)
async def delete_purchase_order(
    po_id: uuid.UUID,
    reason: str | None = Query(None, max_length=255),
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Delete an order that is requested, rejected or cancelled (it is voided and kept in the audit log). Anything further along is refused."""
    await service.delete_purchase_order(db, user.organization_id, po_id, user.id, reason)
    return Response(status_code=204)


def _owner_only(user: User) -> None:
    if not any(r.name == "Farm Owner" for r in user.roles):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the Farm Owner can reverse a purchase order")


@router.get("/purchase-orders/{po_id}/reversal-preview")
async def preview_purchase_order_reversal(
    po_id: uuid.UUID,
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    """What reversing this order would undo, and anything that stops it. Changes nothing."""
    _owner_only(user)
    return await reversal.preview(db, user.organization_id, po_id)


@router.post("/purchase-orders/{po_id}/reverse")
async def reverse_purchase_order(
    po_id: uuid.UUID,
    reason: str = Query(..., min_length=3, max_length=200),
    user: User = Depends(require_permission("procurement.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Undo a received, invoiced or paid order: opposite Finance and stock entries, then void it."""
    _owner_only(user)
    return await reversal.reverse(db, user.organization_id, po_id, user.id, reason.strip())
