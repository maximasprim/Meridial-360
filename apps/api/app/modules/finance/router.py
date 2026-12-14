import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.identity.deps import require_permission
from app.modules.identity.models import User
from app.modules.finance import accounts, asset_capital, schemas, service, stock_posting
from app.modules.finance.models import CashAccountAssignment, FinanceEquityEntry
from app.modules.cycles.deps import CycleSel, cycle_filter, ensure_writable

router = APIRouter(prefix="/api/v1/finance", tags=["finance"])


@router.get("/transactions", response_model=list[schemas.FinanceTransactionOut])
async def list_transactions(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    transaction_type: str | None = Query(None),
    category: str | None = Query(None),
    farm_id: uuid.UUID | None = Query(None),
    activity: str | None = Query(None),
    user: User = Depends(require_permission("finance.read")),
    db: AsyncSession = Depends(get_db),
    cycle: CycleSel | None = Depends(cycle_filter),
):
    return await service.list_transactions(db, user.organization_id, start_date, end_date, transaction_type, category,
                                           farm_id, activity, cycle)


@router.post("/transactions", response_model=schemas.FinanceTransactionOut, status_code=201)
async def record_transaction(
    req: schemas.FinanceTransactionCreate,
    user: User = Depends(require_permission("finance.create")),
    db: AsyncSession = Depends(get_db),
):
    await ensure_writable(db, user.organization_id, req.production_cycle_id)
    txn = await service.record_transaction(db, user.organization_id, user.id, req, reference_type="manual")
    txn.effective_cycle_id = txn.production_cycle_id
    return txn


@router.get("/summary", response_model=schemas.FinanceSummary)
async def summary(
    start_date: date = Query(...),
    end_date: date = Query(...),
    user: User = Depends(require_permission("finance.read")),
    db: AsyncSession = Depends(get_db),
    cycle: CycleSel | None = Depends(cycle_filter),
    investments_as_expenses: bool = Query(False, description="Count an asset purchase in full as an expense (the old way)"),
):
    return await service.get_summary(db, user.organization_id, start_date, end_date, cycle, investments_as_expenses)


@router.get("/orders/{order_id}/invoice", response_model=schemas.InvoiceOut)
async def get_invoice(
    order_id: uuid.UUID,
    user: User = Depends(require_permission("finance.read")),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_invoice_for_order(db, user.organization_id, order_id)


@router.get("/orders/{order_id}/invoice.pdf")
async def get_invoice_pdf(
    order_id: uuid.UUID,
    user: User = Depends(require_permission("finance.read")),
    db: AsyncSession = Depends(get_db),
):
    """Spec §59: 'Generate downloadable PDF.'"""
    from fastapi.responses import Response
    pdf_bytes = await service.render_invoice_pdf_bytes(db, user.organization_id, order_id)
    return Response(
        content=pdf_bytes, media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=invoice_{order_id}.pdf"},
    )


@router.get("/profitability")
async def profitability(
    start_date: date = Query(...),
    end_date: date = Query(...),
    farm_id: uuid.UUID | None = Query(None, description="Limit to one sub-farm"),
    activity: str | None = Query(None, pattern=schemas.ACTIVITY_PATTERN, description="Limit to one activity"),
    user: User = Depends(require_permission("finance.read")),
    db: AsyncSession = Depends(get_db),
    cycle: CycleSel | None = Depends(cycle_filter),
):
    """Income, expense and net by activity, sub-farm, category and month."""
    return await service.get_profitability(db, user.organization_id, start_date, end_date, farm_id, activity, cycle)


# ----------------------------------------------------------------------------------- cash flow, formal accounts
def _range(start_date: date, end_date: date) -> None:
    if end_date < start_date:
        raise HTTPException(422, "end_date must not be before start_date")


@router.get("/cash-flow")
async def cash_flow(
    start_date: date = Query(...), end_date: date = Query(...),
    user: User = Depends(require_permission("finance.read")), db: AsyncSession = Depends(get_db),
):
    """Money actually in and out of the business: what was paid for stock when the order was paid (not when it was used),
    customer payments when they arrived, owner's money separately. Whole organisation (not filtered by cycle)."""
    _range(start_date, end_date)
    return accounts.cash_flow(await accounts.build_journal(db, user.organization_id), start_date, end_date)


@router.get("/accounts/chart")
async def chart_of_accounts(user: User = Depends(require_permission("finance.read"))):
    return [{"code": a.code, "name": a.name, "kind": a.kind, "normal": a.normal} for a in accounts.ACCOUNTS.values()]


@router.get("/accounts/trial-balance")
async def trial_balance(
    as_of: date = Query(default_factory=date.today),
    user: User = Depends(require_permission("finance.read")), db: AsyncSession = Depends(get_db),
):
    return accounts.trial_balance(await accounts.build_journal(db, user.organization_id), as_of)


@router.get("/accounts/income-statement")
async def income_statement(
    start_date: date = Query(...), end_date: date = Query(...),
    user: User = Depends(require_permission("finance.read")), db: AsyncSession = Depends(get_db),
):
    _range(start_date, end_date)
    lines = await accounts.build_journal(db, user.organization_id)
    income, expense = await accounts.management_totals(db, user.organization_id, start_date, end_date)
    statement = accounts.income_statement(lines, start_date, end_date, income, expense)
    statement["asset_disposals"] = await asset_capital.disposals(db, lines, start_date, end_date)     # gains and losses on assets sold
    return statement


@router.get("/accounts/balance-sheet")
async def balance_sheet(
    as_of: date = Query(default_factory=date.today),
    user: User = Depends(require_permission("finance.read")), db: AsyncSession = Depends(get_db),
):
    sheet = accounts.balance_sheet(await accounts.build_journal(db, user.organization_id), as_of)
    # Cross-check the Inventory account against the stock module's own FIFO valuation (it only reflects stock as of today).
    from decimal import Decimal
    from app.modules.inventory.service import valuation_report
    valued = sum((Decimal(str(r.total_value)) for r in await valuation_report(db, user.organization_id)), Decimal("0"))
    book = next(a["amount"] for a in sheet["assets"] if a["code"] == accounts.INVENTORY)
    sheet["inventory_check"] = {"ledger_value": book, "stock_valuation_today": valued, "difference": book - valued,
                                "comparable": as_of >= date.today()}
    return sheet


@router.get("/accounts/ledger")
async def general_ledger(
    account: str = Query(...), start_date: date = Query(...), end_date: date = Query(...),
    user: User = Depends(require_permission("finance.read")), db: AsyncSession = Depends(get_db),
):
    _range(start_date, end_date)
    if account not in accounts.ACCOUNTS:
        raise HTTPException(404, "Unknown account code")
    return accounts.ledger(await accounts.build_journal(db, user.organization_id), account, start_date, end_date)


# --------------------------------------------------------------------------------------------- owner's equity
@router.get("/equity-entries", response_model=list[schemas.EquityEntryOut])
async def list_equity_entries(user: User = Depends(require_permission("finance.read")), db: AsyncSession = Depends(get_db)):
    q = select(FinanceEquityEntry).where(FinanceEquityEntry.organization_id == user.organization_id).order_by(
        FinanceEquityEntry.entry_date.desc(), FinanceEquityEntry.created_at.desc())
    return list((await db.execute(q)).scalars().all())


@router.post("/equity-entries", response_model=schemas.EquityEntryOut, status_code=201)
async def add_equity_entry(
    req: schemas.EquityEntryCreate,
    user: User = Depends(require_permission("finance.create")), db: AsyncSession = Depends(get_db),
):
    """Funding and transfers: opening balance, capital, drawings, loans, and moves between cash / bank / mobile money.
    Append-only: a mistake is fixed with an opposite entry."""
    row = FinanceEquityEntry(organization_id=user.organization_id, entry_type=req.entry_type, amount=req.amount,
                             entry_date=req.entry_date, note=req.note, created_by=user.id,
                             payment_account=req.payment_account, to_account=req.to_account)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


# ------------------------------------------------------------------------------------------ estimated stock costs
@router.get("/stock-costs/estimated")
async def estimated_stock_costs(
    include_reviewed: bool = Query(False),
    user: User = Depends(require_permission("finance.read")), db: AsyncSession = Depends(get_db),
):
    """Stock use whose cost was estimated (FIFO) because none was given, still waiting to be confirmed or corrected."""
    return await stock_posting.list_estimated_costs(db, user.organization_id, include_reviewed)


@router.post("/stock-costs/{movement_id}/review")
async def review_estimated_cost(
    movement_id: uuid.UUID, req: schemas.CostReviewRequest,
    user: User = Depends(require_permission("finance.create")), db: AsyncSession = Depends(get_db),
):
    return await stock_posting.review_estimated_cost(db, user.organization_id, user.id, movement_id, req.unit_cost, req.reason)


# --------------------------------------------------------------------------- cash on hand, bank, mobile money
@router.get("/cash-accounts")
async def cash_accounts(
    as_of: date = Query(default_factory=date.today),
    user: User = Depends(require_permission("finance.read")), db: AsyncSession = Depends(get_db),
):
    """Balance of cash on hand, bank and mobile money, and how many payments still have no account chosen."""
    return accounts.cash_accounts_summary(await accounts.build_journal(db, user.organization_id), as_of)


@router.get("/cash-accounts/unclassified")
async def unclassified_payments(
    as_of: date = Query(default_factory=date.today), limit: int = Query(200, ge=1, le=1000),
    user: User = Depends(require_permission("finance.read")), db: AsyncSession = Depends(get_db),
):
    """Payments and receipts that did not say which account they went through (newest first)."""
    return accounts.unclassified_cash(await accounts.build_journal(db, user.organization_id), as_of, limit)


@router.post("/cash-accounts/assign")
async def assign_cash_account(
    req: schemas.AssignCashRequest,
    user: User = Depends(require_permission("finance.create")), db: AsyncSession = Depends(get_db),
):
    """Say which account these payments went through. Never edits the ledger (it is append-only): it records the choice
    beside it, and the latest choice for a record wins. Only cash movements that can be classified are accepted."""
    lines = await accounts.build_journal(db, user.organization_id)
    ids = set(req.source_ids)
    unknown = ids - accounts.assignable_sources(lines)
    if unknown:
        raise HTTPException(422, f"{len(unknown)} of those records are not payments that can be assigned an account")
    target = accounts.ACCOUNT_CODE[req.payment_account]
    current = {l.source_id: l.account for l in lines if l.assignable}
    changed = [sid for sid in ids if current.get(sid) != target]            # already there: nothing to record
    for sid in changed:
        db.add(CashAccountAssignment(organization_id=user.organization_id, source_id=sid,
                                     payment_account=req.payment_account, created_by=user.id))
    await db.commit()
    return {"assigned": len(changed), "already_there": len(ids) - len(changed), "payment_account": req.payment_account}


# ------------------------------------------------------------------------------------ fixed assets (investments)
@router.get("/fixed-assets")
async def fixed_assets(
    as_of: date = Query(default_factory=date.today),
    user: User = Depends(require_permission("finance.read")), db: AsyncSession = Depends(get_db),
):
    """The assets in the formal books (cost, accumulated depreciation, net book value) and those with a cost recorded that
    are NOT in the books yet."""
    return await asset_capital.register(db, user.organization_id, as_of)


@router.get("/fixed-assets/expense-candidates")
async def asset_expense_candidates(
    every_category: bool = Query(False, description="Not only Equipment expenses"),
    user: User = Depends(require_permission("finance.read")), db: AsyncSession = Depends(get_db),
):
    """Expenses that may have paid for an asset and still have an amount not linked to one."""
    return await asset_capital.expense_candidates(db, user.organization_id, every_category)


@router.post("/fixed-assets/links")
async def link_expense_to_asset(
    req: schemas.AssetLinkRequest,
    user: User = Depends(require_permission("finance.create")), db: AsyncSession = Depends(get_db),
):
    """Say that part of an existing expense (a purchase order, a hand-entered Equipment expense) paid for an asset, so the
    formal books treat it as an investment. Never edits the ledger; the latest link for the pair wins, and 0 undoes it."""
    from decimal import Decimal
    from app.modules.assets.models import Asset
    from app.modules.finance.models import FinanceAssetLink, FinanceStockLink, FinanceTransaction
    org = user.organization_id
    txn = (await db.execute(select(FinanceTransaction).where(FinanceTransaction.id == req.finance_transaction_id,
                                                             FinanceTransaction.organization_id == org))).scalar_one_or_none()
    asset = (await db.execute(select(Asset).where(Asset.id == req.asset_id, Asset.organization_id == org))).scalar_one_or_none()
    if txn is None or asset is None:
        raise HTTPException(404, "Expense or asset not found")
    if txn.transaction_type != "expense" or Decimal(str(txn.amount)) <= 0:
        raise HTTPException(422, "Only an expense can have paid for an asset")
    if txn.reference_type == "asset":
        raise HTTPException(409, "That expense is already the asset's own recorded purchase")
    if (await db.execute(select(FinanceStockLink.id).where(FinanceStockLink.finance_transaction_id == txn.id))).first():
        raise HTTPException(422, "That expense is stock being used up, not the purchase of an asset")
    if asset.purchase_recorded_at is not None:
        raise HTTPException(409, "That asset's cost is already in Finance through its own recorded purchase")
    others = sum((a for aid, a in (await asset_capital.effective_links(db, org, [txn.id])).get(txn.id, {}).items() if aid != asset.id), Decimal("0"))
    if others + req.amount > Decimal(str(txn.amount)):
        raise HTTPException(422, f"Only {Decimal(str(txn.amount)) - others} of that expense is left to link")
    db.add(FinanceAssetLink(organization_id=org, finance_transaction_id=txn.id, asset_id=asset.id, amount=req.amount, created_by=user.id))
    await db.commit()
    return {"finance_transaction_id": txn.id, "asset_id": asset.id, "linked": req.amount,
            "remaining": Decimal(str(txn.amount)) - others - req.amount}
