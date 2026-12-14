"""Fixed assets: which expenses are investments, how they depreciate, and what happens when one is sold.

An asset you keep and use for years is an INVESTMENT: buying it is not an expense. Its cost sits on the balance sheet and is
spread over its useful life as depreciation. Selling it gives a gain or loss (proceeds less what it was worth on the books),
not plain revenue. This module decides, from records that already exist, what is an investment. It stores nothing but the
optional links in finance_asset_links.

What counts as the cost of an asset (its capitalised cost):
  * the ledger expense its own "record purchase" created (reference_type "asset"), and
  * any part of another ledger expense that a person linked to it (a purchase order, a hand-entered Equipment expense).
An asset whose purchase is in neither is NOT in the formal books: it is listed, so the gap is visible and can be closed.

Depreciation uses the Assets module's own `depreciated_value` (straight line, spec section 15) on the capitalised cost, so the
books and the Assets page can never disagree about the method. It is booked at each month end, plus a final stretch up to the
day of a disposal. An asset with no useful life (land, for example) is never depreciated.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.finance.models import FinanceAssetLink, FinanceStockLink, FinanceTransaction
from app.modules.finance.stock_posting import money

ZERO = Decimal("0")


def month_end(d: date) -> date:
    first_of_next = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return first_of_next - timedelta(days=1)


# ------------------------------------------------------------------------------------------------------ links
async def effective_links(db: AsyncSession, org_id: uuid.UUID, ft_ids: list[uuid.UUID] | None = None) -> dict[uuid.UUID, dict[uuid.UUID, Decimal]]:
    """{ledger row id: {asset id: amount}} - the latest link row for each (expense, asset) wins; amount 0 means unlinked."""
    q = select(FinanceAssetLink).where(FinanceAssetLink.organization_id == org_id)
    if ft_ids is not None:
        if not ft_ids:
            return {}
        q = q.where(FinanceAssetLink.finance_transaction_id.in_(ft_ids))
    latest: dict[tuple[uuid.UUID, uuid.UUID], Decimal] = {}
    for row in (await db.execute(q.order_by(FinanceAssetLink.created_at, FinanceAssetLink.id))).scalars():
        latest[(row.finance_transaction_id, row.asset_id)] = Decimal(str(row.amount))
    out: dict[uuid.UUID, dict[uuid.UUID, Decimal]] = {}
    for (ft, asset), amount in latest.items():
        if amount > 0:
            out.setdefault(ft, {})[asset] = amount
    return out


async def asset_has_capital_links(db: AsyncSession, org_id: uuid.UUID, asset_id: uuid.UUID) -> bool:
    rows = (await db.execute(select(FinanceAssetLink.finance_transaction_id).where(
        FinanceAssetLink.organization_id == org_id, FinanceAssetLink.asset_id == asset_id))).scalars().all()
    if not rows:
        return False
    links = await effective_links(db, org_id, list(set(rows)))
    return any(asset_id in per_asset for per_asset in links.values())


def capital_split(txn, links_for_txn: dict[uuid.UUID, Decimal] | None) -> list[tuple[uuid.UUID, Decimal]]:
    """The parts of an expense that are an investment: [(asset id, amount)]. A reversal or an income row never is."""
    amount = Decimal(str(txn.amount))
    if txn.transaction_type != "expense" or amount <= 0:
        return []
    if txn.reference_type == "asset" and txn.reference_id is not None:          # the asset's own "record purchase"
        return [(txn.reference_id, amount)]
    out, left = [], amount
    for asset_id, part in (links_for_txn or {}).items():
        take = min(part, left)                                                   # never more than the expense itself
        if take > 0:
            out.append((asset_id, take))
            left -= take
    return out


# ------------------------------------------------------------------------------------------------ the asset book
@dataclass
class AssetBook:
    """One capitalised asset: its cost, and what depreciation and a disposal do to it."""
    asset_id: uuid.UUID
    cost: Decimal
    start: date                       # when depreciation starts counting (the asset's acquisition date)
    life_years: int | None
    salvage: Decimal
    disposed_on: date | None
    caps: list[tuple[date, Decimal]] = field(default_factory=list)   # (date, amount) of each capitalised payment

    def _acc_raw(self, on: date) -> Decimal:
        """Accumulated depreciation on a day, by the Assets module's own formula; 0 for an asset with no useful life."""
        shim = SimpleNamespace(acquisition_cost=self.cost, acquisition_date=self.start,
                               useful_life_years=self.life_years, salvage_value=min(self.salvage, self.cost))
        from app.modules.assets.service import depreciated_value
        value = depreciated_value(shim, on)
        return ZERO if value is None else money(self.cost - value)

    def schedule(self, today: date) -> tuple[list[tuple[date, Decimal]], Decimal]:
        """([(date, depreciation charge)], accumulated depreciation at the end). A charge at every month end, plus a final
        stretch to the day of a disposal; nothing once the asset is fully depreciated."""
        charges: list[tuple[date, Decimal]] = []
        previous = ZERO
        if self.life_years:
            end = self.disposed_on or month_end(today)
            full = self._acc_raw(self.start + timedelta(days=int(self.life_years * 366) + 1))
            stop = month_end(self.start)
            while stop <= end:
                accumulated = self._acc_raw(stop)
                if accumulated != previous:
                    charges.append((stop, accumulated - previous))
                    previous = accumulated
                if previous >= full:
                    break
                stop = month_end(stop + timedelta(days=1))
            if self.disposed_on is not None and previous < full:
                accumulated = self._acc_raw(self.disposed_on)
                if accumulated != previous:
                    charges.append((self.disposed_on, accumulated - previous))
                    previous = accumulated
        return charges, previous

    def cost_on(self, as_of: date) -> Decimal:
        return sum((a for d, a in self.caps if d <= as_of), ZERO)

    def first_date(self) -> date:
        return min(d for d, _ in self.caps)


def build_books(fts, links_by_ft: dict, assets_by_id: dict) -> dict[uuid.UUID, AssetBook]:
    """Every capitalised asset. `fts` are ledger rows (leave out the expenses that were stock being used up)."""
    caps: dict[uuid.UUID, list[tuple[date, Decimal]]] = {}
    for t in fts:
        for asset_id, amount in capital_split(t, links_by_ft.get(t.id)):
            caps.setdefault(asset_id, []).append((t.transaction_date, amount))
    books: dict[uuid.UUID, AssetBook] = {}
    for asset_id, items in caps.items():
        cost = sum((a for _, a in items), ZERO)
        if cost <= 0:
            continue
        a = assets_by_id.get(asset_id)
        books[asset_id] = AssetBook(
            asset_id=asset_id, cost=cost,
            start=a.acquisition_date if a is not None and a.acquisition_date else min(d for d, _ in items),
            life_years=a.useful_life_years if a is not None else None,
            salvage=Decimal(str(a.salvage_value)) if a is not None and a.salvage_value is not None else ZERO,
            disposed_on=a.disposed_on if a is not None and a.status == "disposed" and a.disposed_on else None,
            caps=items)
    return books


async def _load(db: AsyncSession, org_id: uuid.UUID):
    from app.modules.assets.models import Asset
    assets = (await db.execute(select(Asset).where(Asset.organization_id == org_id))).scalars().all()
    stock_use = set((await db.execute(select(FinanceStockLink.finance_transaction_id).where(FinanceStockLink.organization_id == org_id))).scalars())
    links = await effective_links(db, org_id)
    wanted = set(links)
    fts = [t for t in (await db.execute(select(FinanceTransaction).where(
        FinanceTransaction.organization_id == org_id, FinanceTransaction.transaction_type == "expense"))).scalars()
        if t.id not in stock_use and (t.reference_type == "asset" or t.id in wanted)]
    return assets, {a.id: a for a in assets}, fts, links


# ---------------------------------------------------------------------------------------------------- reports
async def register(db: AsyncSession, org_id: uuid.UUID, as_of: date, today: date | None = None) -> dict:
    """The fixed-asset register as of a day: cost, accumulated depreciation, net book value - and the assets that have a
    cost recorded but are NOT in the books (so nobody is surprised that they are missing)."""
    today = today or date.today()
    assets, by_id, fts, links = await _load(db, org_id)
    books = build_books(fts, links, by_id)
    rows, total_cost, total_acc = [], ZERO, ZERO
    for asset_id, book in sorted(books.items(), key=lambda kv: kv[1].first_date()):
        if book.first_date() > as_of:
            continue
        a = by_id.get(asset_id)
        charges, final_acc = book.schedule(today)
        removed = book.disposed_on is not None and book.disposed_on <= as_of
        cost = ZERO if removed else book.cost_on(as_of)
        acc = ZERO if removed else sum((c for d, c in charges if d <= as_of), ZERO)
        if not removed:
            total_cost += cost
            total_acc += acc
        rows.append({
            "asset_id": asset_id, "asset_number": a.asset_number if a else "", "name": a.name if a else "(asset removed)",
            "asset_type": a.asset_type if a else "", "acquisition_date": book.start, "useful_life_years": book.life_years,
            "cost": money(cost), "accumulated_depreciation": money(acc), "net_book_value": money(cost - acc),
            "status": "disposed" if removed else (a.status if a else ""), "disposed_on": book.disposed_on,
            "depreciated": bool(book.life_years),
        })
    missing = [{
        "asset_id": a.id, "asset_number": a.asset_number, "name": a.name, "asset_type": a.asset_type, "status": a.status,
        "acquisition_date": a.acquisition_date, "acquisition_cost": money(a.acquisition_cost),
        "disposal_proceeds": money(a.disposal_proceeds) if a.disposal_proceeds else None,
    } for a in assets if a.id not in books and a.acquisition_cost is not None and Decimal(str(a.acquisition_cost)) > 0]
    return {"as_of": as_of, "assets": rows, "total_cost": money(total_cost), "total_accumulated_depreciation": money(total_acc),
            "total_net_book_value": money(total_cost - total_acc), "not_in_books": missing}


async def expense_candidates(db: AsyncSession, org_id: uuid.UUID, every_category: bool = False, limit: int = 100) -> list[dict]:
    """Expenses that could be the purchase of an asset and still have an unlinked amount (Equipment by default)."""
    stock_use = set((await db.execute(select(FinanceStockLink.finance_transaction_id).where(FinanceStockLink.organization_id == org_id))).scalars())
    q = select(FinanceTransaction).where(FinanceTransaction.organization_id == org_id, FinanceTransaction.transaction_type == "expense",
                                         FinanceTransaction.amount > 0)
    if not every_category:
        q = q.where(FinanceTransaction.category == "equipment")
    rows = [t for t in (await db.execute(q.order_by(FinanceTransaction.transaction_date.desc(), FinanceTransaction.created_at.desc()))).scalars()
            if t.reference_type != "asset" and t.id not in stock_use]
    links = await effective_links(db, org_id, [t.id for t in rows])
    out = []
    for t in rows:
        used = sum(links.get(t.id, {}).values(), ZERO)
        left = Decimal(str(t.amount)) - used
        if left > 0:
            out.append({"finance_transaction_id": t.id, "transaction_date": t.transaction_date, "category": t.category,
                        "description": t.description, "reference_type": t.reference_type, "amount": money(t.amount),
                        "linked": money(used), "remaining": money(left)})
        if len(out) >= limit:
            break
    return out


async def capital_in_range(db: AsyncSession, org_id: uuid.UUID, start: date, end: date) -> dict[str, Decimal]:
    """Part of the expenses dated in [start, end] that are investments, by ledger category (for the management Summary)."""
    stock_use = set((await db.execute(select(FinanceStockLink.finance_transaction_id).where(FinanceStockLink.organization_id == org_id))).scalars())
    rows = [t for t in (await db.execute(select(FinanceTransaction).where(
        FinanceTransaction.organization_id == org_id, FinanceTransaction.transaction_type == "expense",
        FinanceTransaction.transaction_date >= start, FinanceTransaction.transaction_date <= end))).scalars() if t.id not in stock_use]
    links = await effective_links(db, org_id, [t.id for t in rows])
    out: dict[str, Decimal] = {}
    for t in rows:
        part = sum((a for _, a in capital_split(t, links.get(t.id))), ZERO)
        if part > 0:
            out[t.category] = out.get(t.category, ZERO) + part
    return out


async def summary_effects(db: AsyncSession, org_id: uuid.UUID, start: date, end: date, today: date | None = None) -> dict[str, Decimal]:
    """What assets do to profit in a period, for the management Summary: depreciation charged, and the book value of assets
    sold or written off. The same schedule the formal books use, so the two views cannot disagree."""
    today = today or date.today()
    _, by_id, fts, links = await _load(db, org_id)
    depreciation, book_value_sold = ZERO, ZERO
    for book in build_books(fts, links, by_id).values():
        charges, accumulated = book.schedule(today)
        depreciation += sum((c for on, c in charges if start <= on <= end), ZERO)
        if book.disposed_on is not None and start <= max(book.disposed_on, book.first_date()) <= end:
            book_value_sold += book.cost - accumulated
    return {"depreciation": money(depreciation), "book_value_sold": money(book_value_sold)}


async def disposals(db: AsyncSession, lines, start: date, end: date) -> dict:
    """Gains and losses on assets sold or written off in a period: what came in, what the asset was worth on the books."""
    from app.modules.assets.models import Asset
    from app.modules.finance.accounts import BOOK_VALUE_SOLD
    book_value: dict[uuid.UUID, Decimal] = {}
    for l in lines:
        if l.source_type == "asset_disposal" and l.account == BOOK_VALUE_SOLD and start <= l.date <= end:
            book_value[l.source_id] = book_value.get(l.source_id, ZERO) + l.debit - l.credit
    if not book_value:
        return {"items": [], "net_gain_loss": ZERO}
    assets = {a.id: a for a in (await db.execute(select(Asset).where(Asset.id.in_(list(book_value))))).scalars()}
    items, net = [], ZERO
    for asset_id, bv in book_value.items():
        a = assets.get(asset_id)
        proceeds = Decimal(str(a.disposal_proceeds)) if a is not None and a.disposal_proceeds else ZERO
        gain = proceeds - bv
        net += gain
        items.append({"asset_id": asset_id, "asset_number": a.asset_number if a else "", "name": a.name if a else "",
                      "method": a.disposal_method if a else None, "disposed_on": a.disposed_on if a else None,
                      "proceeds": money(proceeds), "book_value": money(bv), "gain_loss": money(gain)})
    items.sort(key=lambda r: (r["disposed_on"] or date.min, r["asset_number"]))
    return {"items": items, "net_gain_loss": money(net)}
