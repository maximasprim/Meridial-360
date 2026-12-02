import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.feedlot import batch_management, schemas, service
from app.modules.identity.deps import get_current_user, require_any_permission, require_permission
from app.modules.identity.service import get_user_permissions
from app.modules.identity.models import User
from app.modules.cycles.deps import CycleSel, cycle_filter

router = APIRouter(prefix="/api/v1/feedlot", tags=["feedlot"])


# ---- intake batches
@router.get("/intake-batches", response_model=list[schemas.IntakeBatchOut])
async def list_intake_batches(user: User = Depends(require_permission("feedlot.read")), db: AsyncSession = Depends(get_db),
                              cycle: CycleSel | None = Depends(cycle_filter)):
    return await service.list_intake_batches(db, user.organization_id, cycle)


@router.post("/intake-batches", response_model=schemas.IntakeBatchOut, status_code=201)
async def create_intake_batch(req: schemas.IntakeBatchCreate, user: User = Depends(require_any_permission("feedlot.intake", "feedlot.manage")),
                              db: AsyncSession = Depends(get_db)):
    return await service.create_intake_batch(db, user.organization_id, req)


@router.patch("/intake-batches/{batch_id}", response_model=schemas.IntakeBatchOut)
async def update_intake_batch(batch_id: uuid.UUID, req: schemas.IntakeBatchUpdate,
                              user: User = Depends(require_permission("feedlot.manage")), db: AsyncSession = Depends(get_db)):
    return await service.update_intake_batch(db, user.organization_id, batch_id, req)


@router.delete("/intake-batches/{batch_id}", status_code=204)
async def delete_intake_batch(batch_id: uuid.UUID, user: User = Depends(require_permission("feedlot.manage")),
                              db: AsyncSession = Depends(get_db)):
    await service.delete_intake_batch(db, user.organization_id, batch_id)


@router.post("/intake-batches/{batch_id}/animals", status_code=201)
async def register_animals(batch_id: uuid.UUID, req: schemas.RegisterAnimalsRequest,
                           user: User = Depends(require_any_permission("feedlot.intake", "feedlot.manage")), db: AsyncSession = Depends(get_db)):
    batch = await service.get_intake_batch(db, user.organization_id, batch_id)
    return await service.register_batch_animals(db, user.organization_id, user.id, batch, req)


@router.post("/intake-batches/{batch_id}/link")
async def link_animals(batch_id: uuid.UUID, req: schemas.LinkExistingRequest,
                       user: User = Depends(require_any_permission("feedlot.intake", "feedlot.manage")), db: AsyncSession = Depends(get_db)):
    batch = await service.get_intake_batch(db, user.organization_id, batch_id)
    return await service.link_existing_animals(db, user.organization_id, batch, req)


@router.get("/intake-batches/{batch_id}/animals")
async def intake_batch_animals(batch_id: uuid.UUID, user: User = Depends(require_permission("feedlot.read")), db: AsyncSession = Depends(get_db)):
    return await batch_management.intake_batch_animals(db, user.organization_id, batch_id)


@router.post("/intake-batches/{batch_id}/transfer")
async def transfer_animals(batch_id: uuid.UUID, req: schemas.TransferAnimalsRequest,
                           user: User = Depends(require_permission("feedlot.manage")), db: AsyncSession = Depends(get_db)):
    return await batch_management.transfer_animals(db, user.organization_id, user.id, batch_id, req)


@router.post("/intake-batches/{batch_id}/remove-animals")
async def remove_animals(batch_id: uuid.UUID, req: schemas.RemoveAnimalsRequest,
                         user: User = Depends(require_permission("feedlot.manage")), db: AsyncSession = Depends(get_db)):
    return await batch_management.remove_animals(db, user.organization_id, user.id, batch_id, req)


# ---- sale batches
@router.get("/sale-batches", response_model=list[schemas.SaleBatchOut])
async def list_sale_batches(user: User = Depends(require_permission("feedlot.read")), db: AsyncSession = Depends(get_db),
                            cycle: CycleSel | None = Depends(cycle_filter)):
    return await service.list_sale_batches(db, user.organization_id, cycle)


@router.post("/sale-batches", response_model=schemas.SaleBatchOut, status_code=201)
async def create_sale_batch(req: schemas.SaleBatchCreate, user: User = Depends(require_permission("livestock.sell")),
                            db: AsyncSession = Depends(get_db)):
    return await service.create_sale_batch(db, user.organization_id, req)


@router.patch("/sale-batches/{batch_id}", response_model=schemas.SaleBatchOut)
async def update_sale_batch(batch_id: uuid.UUID, req: schemas.SaleBatchUpdate,
                            user: User = Depends(require_permission("livestock.sell")), db: AsyncSession = Depends(get_db)):
    return await service.update_sale_batch(db, user.organization_id, batch_id, req)


@router.post("/sale-batches/{batch_id}/sales")
async def record_batch_sales(batch_id: uuid.UUID, req: schemas.BatchSaleRequest,
                             user: User = Depends(require_permission("livestock.sell")), db: AsyncSession = Depends(get_db)):
    batch = await service.get_sale_batch(db, user.organization_id, batch_id)
    return await service.record_batch_sales(db, user.organization_id, user.id, batch, req)


@router.get("/sale-batches/{batch_id}/animals")
async def sale_batch_animals(batch_id: uuid.UUID, user: User = Depends(require_permission("feedlot.read")), db: AsyncSession = Depends(get_db)):
    return await batch_management.sale_batch_animals(db, user.organization_id, batch_id)


@router.delete("/sale-batches/{batch_id}", status_code=204)
async def delete_sale_batch(batch_id: uuid.UUID, user: User = Depends(require_permission("livestock.sell")), db: AsyncSession = Depends(get_db)):
    await batch_management.delete_sale_batch(db, user.organization_id, batch_id)


@router.patch("/exits/{exit_id}")
async def edit_sale(exit_id: uuid.UUID, req: schemas.EditSaleRequest,
                    user: User = Depends(require_permission("livestock.sell")), db: AsyncSession = Depends(get_db)):
    return await batch_management.edit_sale(db, user.organization_id, user.id, exit_id, req)


@router.post("/exits/{exit_id}/reverse")
async def reverse_exit(exit_id: uuid.UUID, req: schemas.ReverseExitRequest,
                       user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Put an animal back on the farm. A sale needs `livestock.sell` (it also reverses the money); a cull or death needs
    `feedlot.manage`. The exit's type is only known once it is loaded, so the check happens here."""
    perms = await get_user_permissions(db, user)
    ex = await service.get_exit(db, user.organization_id, exit_id)
    need = "livestock.sell" if ex.exit_type == "sold" else "feedlot.manage"
    if need not in perms:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing required permission: {need}")
    return await batch_management.reverse_exit(db, user.organization_id, user.id, exit_id, req.reason)


# ---- single-animal exits
@router.post("/animals/{animal_id}/sale", status_code=201)
async def sell_animal(animal_id: uuid.UUID, req: schemas.SaleRequest,
                      user: User = Depends(require_permission("livestock.sell")), db: AsyncSession = Depends(get_db)):
    animal = await service._resolve_animal(db, user.organization_id, animal_id=animal_id)
    if not animal:
        raise service._404("Animal")
    batch = await service.get_sale_batch(db, user.organization_id, req.sale_batch_id) if req.sale_batch_id else None
    ex = await service.record_sale(db, user.organization_id, user.id, animal, exit_date=req.exit_date,
                                   weight=req.exit_weight_kg, price=req.price_per_kg, sale_batch=batch,
                                   customer_id=req.customer_id, salesperson=req.salesperson)
    return {"animal_id": str(animal.id), "amount": float(ex.amount), "price_per_kg": float(ex.price_per_kg)}


@router.post("/animals/{animal_id}/cull", status_code=201)
async def cull_animal(animal_id: uuid.UUID, req: schemas.CullRequest,
                      user: User = Depends(require_permission("feedlot.manage")), db: AsyncSession = Depends(get_db)):
    animal = await service._resolve_animal(db, user.organization_id, animal_id=animal_id)
    if not animal:
        raise service._404("Animal")
    ex = await service.record_cull(db, user.organization_id, user.id, animal, req)
    return {"animal_id": str(animal.id), "exit_type": ex.exit_type}


# ---- weigh days
@router.post("/weigh-days", status_code=201)
async def record_weigh_day(req: schemas.BulkWeighRequest, user: User = Depends(require_permission("feedlot.weigh")),
                           db: AsyncSession = Depends(get_db)):
    return await service.bulk_weigh(db, user.organization_id, user.id, req)


@router.get("/weigh-days")
async def list_weigh_days(user: User = Depends(require_permission("feedlot.read")), db: AsyncSession = Depends(get_db),
                          cycle: CycleSel | None = Depends(cycle_filter)):
    return await service.list_weigh_sessions(db, user.organization_id, cycle=cycle)


# ---- analytics
@router.get("/performance")
async def performance(as_of: date | None = Query(None), intake_batch_id: uuid.UUID | None = Query(None),
                      sale_batch_id: uuid.UUID | None = Query(None), state: str | None = Query(None, pattern="^(active|sold|culled|died)$"),
                      user: User = Depends(require_permission("feedlot.read")), db: AsyncSession = Depends(get_db),
                      cycle: CycleSel | None = Depends(cycle_filter)):
    return await service.performance(db, user.organization_id, as_of, intake_batch_id, sale_batch_id, state, cycle)


@router.get("/profitability")
async def profitability(as_of: date | None = Query(None), intake_batch_id: uuid.UUID | None = Query(None),
                        sale_batch_id: uuid.UUID | None = Query(None),
                        user: User = Depends(require_permission("feedlot.read")), db: AsyncSession = Depends(get_db),
                        cycle: CycleSel | None = Depends(cycle_filter)):
    return await service.profitability(db, user.organization_id, as_of, intake_batch_id, sale_batch_id, cycle)


# ---- costing documents
@router.get("/costing", response_model=list[schemas.CostingDocumentOut])
async def list_costing(kind: str | None = Query(None), user: User = Depends(require_permission("feedlot.read")),
                       db: AsyncSession = Depends(get_db), cycle: CycleSel | None = Depends(cycle_filter)):
    return await service.list_costing_docs(db, user.organization_id, kind, cycle)


@router.post("/costing", response_model=schemas.CostingDocumentOut, status_code=201)
async def create_costing(req: schemas.CostingDocumentCreate, user: User = Depends(require_permission("feedlot.manage")),
                         db: AsyncSession = Depends(get_db)):
    return await service.create_costing_doc(db, user.organization_id, req)


@router.patch("/costing/{doc_id}", response_model=schemas.CostingDocumentOut)
async def update_costing(doc_id: uuid.UUID, req: schemas.CostingDocumentUpdate,
                         user: User = Depends(require_permission("feedlot.manage")), db: AsyncSession = Depends(get_db)):
    return await service.update_costing_doc(db, user.organization_id, doc_id, req)


@router.delete("/costing/{doc_id}", status_code=204)
async def delete_costing(doc_id: uuid.UUID, user: User = Depends(require_permission("feedlot.manage")),
                         db: AsyncSession = Depends(get_db)):
    await service.delete_costing_doc(db, user.organization_id, doc_id)


# ---- worksheet import / export (Sahara Oasis "Bulls WG Worksheet" format)
from fastapi import File, HTTPException, UploadFile  # noqa: E402
from pydantic import BaseModel  # noqa: E402

MAX_WORKSHEET_BYTES = 15 * 1024 * 1024


@router.post("/worksheet/import")
async def import_worksheet(
    file: UploadFile = File(...),
    dry_run: bool = Query(True, description="Preview only: nothing is saved. Set false to commit."),
    farm_id: uuid.UUID | None = Query(None),
    include_costing: bool = Query(True),
    post_to_finance: bool = Query(True, description="Also record the NEW sales and purchases in Finance (each at most once)."),
    production_cycle_id: uuid.UUID | None = Query(None, description="Put the imported batches, sale batches and costing documents into this production cycle."),
    move_batches: bool = Query(True, description="An animal whose tag the worksheet lists under a different batch is moved to that batch (the worksheet is the truth). False = leave it alone and report it."),
    reconcile: bool = Query(True, description="Correct weights the worksheet changed on animals that already exist (wrong imported weights are voided, the right ones added). False = only add new dates, as before."),
    user: User = Depends(require_permission("feedlot.manage")),
    db: AsyncSession = Depends(get_db),
):
    from app.modules.feedlot.worksheet_import import import_worksheet as run_import
    if not (file.filename or "").lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Upload an Excel .xlsx workbook")
    content = await file.read(MAX_WORKSHEET_BYTES + 1)
    if len(content) > MAX_WORKSHEET_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Workbook is larger than 15 MB")
    return await run_import(db, user.organization_id, user.id, content, farm_id=farm_id,
                            dry_run=dry_run, include_costing=include_costing, post_to_finance=post_to_finance,
                            production_cycle_id=production_cycle_id, reconcile=reconcile, source="upload",
                            filename=file.filename, move_batches=move_batches)


class WorksheetSyncIn(BaseModel):
    sheet_url: str = ""
    enabled: bool = False
    production_cycle_id: uuid.UUID | None = None
    post_to_finance: bool = True
    include_costing: bool = True


@router.get("/worksheet/sync")
async def worksheet_sync_config(user: User = Depends(require_permission("feedlot.manage")), db: AsyncSession = Depends(get_db)):
    """Where the Google Sheet is, whether it is imported automatically, and how the last run went."""
    from app.modules.feedlot import worksheet_sync
    return await worksheet_sync.get_config(db, user.organization_id)


@router.put("/worksheet/sync")
async def worksheet_sync_save(req: WorksheetSyncIn, user: User = Depends(require_permission("feedlot.manage")),
                              db: AsyncSession = Depends(get_db)):
    from app.modules.feedlot import worksheet_sync
    return await worksheet_sync.save_config(db, user.organization_id, user.id, sheet_url=req.sheet_url, enabled=req.enabled,
                                            production_cycle_id=req.production_cycle_id, post_to_finance=req.post_to_finance,
                                            include_costing=req.include_costing)


@router.post("/worksheet/sync/run")
async def worksheet_sync_run(dry_run: bool = Query(False, description="Preview what would change; nothing is saved."),
                             force: bool = Query(False, description="Import even if the sheet looks unchanged."),
                             user: User = Depends(require_permission("feedlot.manage")), db: AsyncSession = Depends(get_db)):
    """Import the Google Sheet now (the same thing the daily automatic run does)."""
    from app.modules.feedlot import worksheet_sync
    return await worksheet_sync.run_sync(db, user.organization_id, dry_run=dry_run, force=force)


@router.get("/worksheet/versions")
async def worksheet_versions_list(user: User = Depends(require_permission("feedlot.manage")), db: AsyncSession = Depends(get_db)):
    """Every worksheet that was imported or restored, newest first."""
    from app.modules.feedlot import worksheet_versions
    return await worksheet_versions.list_versions(db, user.organization_id)


@router.get("/worksheet/versions/{version_id}/download")
async def worksheet_version_download(version_id: uuid.UUID, user: User = Depends(require_permission("feedlot.manage")),
                                     db: AsyncSession = Depends(get_db)):
    from fastapi.responses import Response
    from app.modules.feedlot import worksheet_versions
    v, content = await worksheet_versions.get_file(db, user.organization_id, version_id)
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="Worksheet_version_{v.version_no}.xlsx"'})


@router.post("/worksheet/versions/{version_id}/restore")
async def worksheet_version_restore(version_id: uuid.UUID,
                                    dry_run: bool = Query(True, description="Preview only: nothing is saved. Set false to restore."),
                                    user: User = Depends(require_permission("feedlot.manage")), db: AsyncSession = Depends(get_db)):
    """Put the weights on existing animals back to what an earlier worksheet said. Does not delete animals, sales or
    Finance entries. Recorded as a new version, so it can be undone by restoring the version before it."""
    from app.modules.feedlot import worksheet_versions
    return await worksheet_versions.restore_version(db, user.organization_id, user.id, version_id, dry_run=dry_run)


@router.post("/worksheet/unpost")
async def worksheet_unpost(production_cycle_id: uuid.UUID | None = Query(None, description="Only this cycle; omit for the whole organisation."),
                           dry_run: bool = Query(True, description="Preview only: nothing is saved."),
                           confirm: str | None = Query(None, description="Must be UNPOST to apply."),
                           user: User = Depends(require_permission("feedlot.manage")), db: AsyncSession = Depends(get_db)):
    """Set aside every weight the worksheet imported. The farm's own entries stay. Reversible by restoring a version."""
    from app.modules.feedlot import worksheet_versions
    return await worksheet_versions.unpost_weights(db, user.organization_id, user.id, cycle_id=production_cycle_id,
                                                   dry_run=dry_run, confirm=confirm)


@router.post("/finance-align")
async def finance_align(production_cycle_id: uuid.UUID | None = Query(None, description="Only this cycle; omit for the whole organisation."),
                        dry_run: bool = Query(True, description="Preview only: nothing is posted."),
                        dating: str = Query("original", description="original = correct each month; today = one entry dated today."),
                        user: User = Depends(require_permission("feedlot.manage")), db: AsyncSession = Depends(get_db)):
    """Bring the Finance ledger's livestock PURCHASES in line with the worksheet's batches by adding adjusting entries
    (the ledger is append-only, so nothing is edited). Run after an import that moved animals between batches."""
    from app.modules.feedlot import finance_align_sync
    return await finance_align_sync.align_purchases(db, user.organization_id, user.id, cycle_id=production_cycle_id,
                                                    dry_run=dry_run, dating=dating)


@router.post("/ledger-sync")
async def sync_ledger(
    dry_run: bool = Query(True, description="Preview only: shows what would be posted. Set false to post."),
    include_purchases: bool = Query(True, description="Also book purchase costs of feedlot animals."),
    confirm_overlap: bool = Query(False, description="Post even though Finance already holds manually typed entries of the same kind."),
    user: User = Depends(require_permission("feedlot.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Catch-up: books feedlot sales/purchases that exist but never reached Finance (for example
    worksheets imported before the importer posted to Finance). Each sale/purchase is posted at most
    once, so this is safe to repeat; it refuses to apply over manually typed Finance entries of the
    same kind unless you confirm they are different."""
    from app.modules.feedlot import ledger_sync
    return await ledger_sync.reconcile(db, user.organization_id, user.id, dry_run=dry_run,
                                       include_purchases=include_purchases, confirm_overlap=confirm_overlap)


@router.get("/worksheet/export")
async def export_worksheet(
    as_of: date | None = Query(None, description="Report as at this date (default: latest weigh/sale date)"),
    user: User = Depends(require_permission("feedlot.read")),
    db: AsyncSession = Depends(get_db),
    cycle: CycleSel | None = Depends(cycle_filter),
):
    from fastapi.responses import Response
    from app.modules.feedlot.worksheet_export import export_worksheet as build
    content, meta = await build(db, user.organization_id, as_of, cycle)
    name = f"Bulls_WG_Worksheet_{meta['as_of']}.xlsx"
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Worksheet-As-Of": meta["as_of"]})
