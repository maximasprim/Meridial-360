import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.identity.deps import require_permission
from app.modules.identity.models import User
from app.modules.payroll import schemas, service

router = APIRouter(prefix="/api/v1/payroll", tags=["payroll"])
_perm = require_permission("payroll.manage")


@router.get("/settings", response_model=schemas.SettingsOut)
async def get_settings(user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return service.settings_out(await service.get_settings(db, user.organization_id))


@router.put("/settings", response_model=schemas.SettingsOut)
async def put_settings(req: schemas.SettingsIn, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return service.settings_out(await service.update_settings(db, user.organization_id, req))


@router.get("/pay-items", response_model=list[schemas.PayItemOut])
async def list_items(employee_id: uuid.UUID | None = Query(None), user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.list_items(db, user.organization_id, employee_id)


@router.post("/pay-items", response_model=schemas.PayItemOut, status_code=201)
async def add_item(req: schemas.PayItemCreate, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.add_item(db, user.organization_id, req)


@router.patch("/pay-items/{item_id}", response_model=schemas.PayItemOut)
async def update_item(item_id: uuid.UUID, req: schemas.PayItemUpdate, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.update_item(db, user.organization_id, item_id, req)


@router.delete("/pay-items/{item_id}", status_code=204)
async def delete_item(item_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    await service.delete_item(db, user.organization_id, item_id)


@router.get("/runs", response_model=list[schemas.RunOut])
async def list_runs(user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.list_runs(db, user.organization_id)


@router.post("/runs", response_model=schemas.RunDetail, status_code=201)
async def create_run(req: schemas.RunCreate, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    """Start a month's payroll: one draft payslip for each employee who has basic pay set."""
    return await service.create_run(db, user.organization_id, user.id, req)


@router.get("/runs/{run_id}", response_model=schemas.RunDetail)
async def get_run(run_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.run_detail(db, user.organization_id, run_id)


@router.delete("/runs/{run_id}", status_code=204)
async def delete_run(run_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    await service.delete_run(db, user.organization_id, run_id)


@router.post("/runs/{run_id}/recalculate", response_model=schemas.RunDetail)
async def recalculate(run_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.recalculate_run(db, user.organization_id, run_id)


@router.post("/runs/{run_id}/approve", response_model=schemas.RunDetail)
async def approve(run_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.approve_run(db, user.organization_id, user.id, run_id)


@router.post("/runs/{run_id}/reopen", response_model=schemas.RunDetail)
async def reopen(run_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.reopen_run(db, user.organization_id, run_id)


@router.post("/runs/{run_id}/pay", response_model=schemas.RunDetail)
async def pay(run_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    """Mark the run paid and record its cost in Finance as one labour expense."""
    return await service.pay_run(db, user.organization_id, user.id, run_id)


@router.get("/runs/{run_id}/export")
async def export(run_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    text, name = await service.export_csv(db, user.organization_id, run_id)
    return Response(content=text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store"})


@router.get("/payslips/{payslip_id}", response_model=schemas.PayslipOut)
async def get_payslip(payslip_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.payslip_detail(db, user.organization_id, payslip_id)


@router.delete("/payslips/{payslip_id}", response_model=schemas.RunDetail)
async def remove_payslip(payslip_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.remove_payslip(db, user.organization_id, payslip_id)


@router.post("/payslips/{payslip_id}/adjustments", response_model=schemas.PayslipOut, status_code=201)
async def add_adjustment(payslip_id: uuid.UUID, req: schemas.AdjustmentCreate, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.add_adjustment(db, user.organization_id, payslip_id, req)


@router.delete("/payslips/{payslip_id}/adjustments/{adjustment_id}", response_model=schemas.PayslipOut)
async def remove_adjustment(payslip_id: uuid.UUID, adjustment_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    return await service.remove_adjustment(db, user.organization_id, payslip_id, adjustment_id)


@router.get("/payslips/{payslip_id}/pdf")
async def payslip_pdf(payslip_id: uuid.UUID, user: User = Depends(_perm), db: AsyncSession = Depends(get_db)):
    data, name = await service.payslip_pdf(db, user.organization_id, payslip_id)
    return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store"})
