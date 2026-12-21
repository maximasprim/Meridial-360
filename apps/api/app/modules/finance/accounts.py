"""Formal accounts, derived from the records the farm already keeps.

The ledger every module writes to (finance_transactions) is single-entry: it knows income and expense, nothing else. Rather
than rewrite every writer, this module BUILDS a balanced double-entry journal on request from the source records, and
produces the formal reports from it: trial balance, income statement, balance sheet, general ledger - and the cash-flow
report, which is the movement on the cash account.

Nothing here is stored and nothing existing is changed, so it cannot disagree with the books it is derived from, and it
cannot break them. Every journal entry is built balanced (debits = credits) and every leg of an entry carries one date, so
the trial balance balances for any date and the balance sheet always balances.

What the ledger already is: essentially CASH-based - income is posted when money arrives (credit sales sit in the
receivables ledger, and their income posts as the customer pays) and expenses when money leaves, with ONE exception:
stock. Buying stock is not an expense; using it is. The journal below adds the missing sides of the picture:

  customer cash sale / shop order        Dr Cash                  Cr Revenue
  credit sale (receivables charge)       Dr Accounts receivable   Cr Revenue            (revenue when invoiced)
  customer payment of an account         Dr Cash                  Cr Accounts receivable
  sale reversed / bad debt written off   Dr Revenue | Bad debts   Cr Accounts receivable
  expense paid (incl. non-stock PO lines) Dr Expense              Cr Cash
  stock received on a purchase order     Dr Inventory             Cr Accounts payable
  purchase order paid (its stock lines)  Dr Accounts payable      Cr Cash
  stock bought outside an order          Dr Inventory             Cr Cash
  opening stock                          Dr Inventory             Cr Owner's capital
  stock used (consumption/waste/expiry)  Dr Expense (as in Finance)  Cr Inventory
  other stock changes with a cost        Dr/Cr Inventory          Cr/Dr Stock adjustments
  owner puts money in / takes it out     Dr Cash | Drawings       Cr Owner's capital | Cash

Which cash account? The ledger never recorded how a payment was made, so each cash movement is placed like this:
  1. a person assigned it (cash_account_assignments; the latest assignment wins, which is how a mistake is fixed), else
  2. it is worked out from the record it belongs to: a customer payment's method, a purchase order's payment method, a shop
     order's payment provider, or the account chosen on a funding entry, else
  3. it goes to "Cash and bank not yet classified" - never guessed. Assign those from the Cash & bank tab.
Cash on hand, Bank and M-Pesa/mobile money are separate accounts; transfers between them, loans and the owner's money are
"Funding & transfers" entries.

Assets you keep for years are INVESTMENTS (see asset_capital.py): their purchase is not an expense. It goes to Fixed assets,
is depreciated at each month end, and a sale removes the asset and shows its book value beside the proceeds (so the net is the
gain or loss):

  asset bought (its own record, or a linked expense)  Dr Fixed assets           Cr Cash
  depreciation, each month end                        Dr Depreciation           Cr Accumulated depreciation
  asset sold or written off                           Dr Accumulated depreciation + Book value sold   Cr Fixed assets
                                                      (the cash received is booked as before: Dr Cash  Cr Asset sale proceeds)

Deliberate simplifications (the same ones the management view makes, so the two views agree):
  * expenses are recognised when paid or used, not when invoiced (non-stock purchase-order lines are booked when paid);
  * livestock acquisitions are expensed (animals bought to fatten and resell are not investments), and an asset whose
    purchase is not recorded in Finance is not in these books at all (the Fixed assets tab lists them).
The income statement carries a reconciliation back to the management profit, listing every difference.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.finance import asset_capital
from app.modules.finance.models import CashAccountAssignment, FinanceEquityEntry, FinanceStockLink, FinanceTransaction
from app.modules.finance.stock_posting import ledger_date, money

ZERO = Decimal("0")

CASH, BANK, MOBILE_MONEY, UNCLASSIFIED = "1000", "1010", "1020", "1090"
CASH_ACCOUNTS = (CASH, BANK, MOBILE_MONEY, UNCLASSIFIED)
ACCOUNT_CODE = {"cash": CASH, "bank": BANK, "mobile_money": MOBILE_MONEY}       # payment_account value -> account code
# How a payment was made (customer payments, purchase orders, shop-order providers) -> the kind of account.
METHOD_TO_ACCOUNT = {"cash": "cash", "bank": "bank", "cheque": "bank", "stripe": "bank", "mpesa": "mobile_money", "mobile_money": "mobile_money"}
AR, INVENTORY, AP, LOANS, CAPITAL, DRAWINGS = "1100", "1200", "2000", "2100", "3000", "3100"
FIXED_ASSETS, ACC_DEPRECIATION = "1500", "1510"
DEPRECIATION, BOOK_VALUE_SOLD = "5240", "5245"
BAD_DEBTS, STOCK_ADJUSTMENTS = "5700", "5800"
OTHER_REVENUE, OTHER_EXPENSE = "4900", "5900"


@dataclass(frozen=True)
class Account:
    code: str
    name: str
    kind: str          # asset | liability | equity | revenue | expense
    normal: str        # debit | credit: the side an increase goes on


def _accounts() -> dict[str, Account]:
    a: list[Account] = [
        Account(CASH, "Cash on hand", "asset", "debit"),
        Account(BANK, "Bank", "asset", "debit"),
        Account(MOBILE_MONEY, "M-Pesa and mobile money", "asset", "debit"),
        Account(UNCLASSIFIED, "Cash and bank not yet classified", "asset", "debit"),
        Account(AR, "Accounts receivable (customers owe us)", "asset", "debit"),
        Account(INVENTORY, "Inventory (stock on hand)", "asset", "debit"),
        Account(FIXED_ASSETS, "Fixed assets (at cost)", "asset", "debit"),
        Account(ACC_DEPRECIATION, "Less: accumulated depreciation", "asset", "credit"),
        Account(AP, "Accounts payable (we owe suppliers)", "liability", "credit"),
        Account(LOANS, "Loans payable", "liability", "credit"),
        Account(CAPITAL, "Owner's capital", "equity", "credit"),
        Account(DRAWINGS, "Owner's drawings", "equity", "debit"),
    ]
    revenue = [("4000", "Livestock sales", "livestock_sale"), ("4010", "Milk sales", "milk_sale"), ("4020", "Crop sales", "crop_sale"),
               ("4030", "Fodder sales", "fodder_sale"), ("4040", "Poultry sales", "poultry_sale"), ("4045", "Egg sales", "egg_sale"),
               ("4050", "Fish sales", "fish_sale"), ("4060", "Rabbit sales", "rabbit_sale"), ("4070", "Training revenue", "training_revenue"),
               ("4080", "Proceeds from asset sales", "asset_sale"), ("4090", "Manure sales", "manure_sale"),
               ("4100", "Hides and skins sales", "hides_skins_sale"), ("4110", "Breeding and stud services", "breeding_service"),
               ("4120", "Grants and subsidies", "grants_subsidies"), ("4130", "Rental income", "rental_income"),
               ("4140", "Interest income", "interest_income"), (OTHER_REVENUE, "Other revenue", "other_revenue")]
    expense = [("5000", "Feed", "feed"), ("5010", "Veterinary", "veterinary"), ("5020", "Livestock acquisition", "livestock_acquisition"),
               ("5030", "Labour", "labour"), ("5040", "Transport", "transport"), ("5050", "Utilities", "utilities"),
               ("5060", "Maintenance", "maintenance"), ("5070", "Equipment", "equipment"), ("5080", "Marketing", "marketing"),
               ("5090", "Payment processing fees", "payment_processing_fee"), ("5100", "Seed", "seed"), ("5110", "Fertilizer", "fertilizer"),
               ("5120", "Chemicals", "chemicals"), ("5130", "Fuel", "fuel"), ("5140", "Lease", "lease"), ("5150", "Insurance", "insurance"),
               ("5160", "Bank charges", "bank_charges"), ("5170", "Mobile money charges", "mobile_money_charges"),
               ("5180", "Interest expense", "interest_expense"), ("5190", "Taxes and licences", "taxes_licenses"),
               ("5200", "Professional fees", "professional_fees"), ("5210", "Communication", "communication"),
               ("5220", "Packaging", "packaging"), ("5230", "Breeding and AI costs", "breeding_costs"),
               (DEPRECIATION, "Depreciation", None), (BOOK_VALUE_SOLD, "Book value of assets sold or written off", None),
               (BAD_DEBTS, "Bad debts written off", None), (STOCK_ADJUSTMENTS, "Stock adjustments and unrecorded usage", None),
               (OTHER_EXPENSE, "Other expenses", "other_expense")]
    a += [Account(c, n, "revenue", "credit") for c, n, _ in revenue]
    a += [Account(c, n, "expense", "debit") for c, n, _ in expense]
    return {x.code: x for x in a}


ACCOUNTS: dict[str, Account] = _accounts()
REVENUE_BY_CATEGORY = {"livestock_sale": "4000", "milk_sale": "4010", "crop_sale": "4020", "fodder_sale": "4030", "poultry_sale": "4040",
                       "egg_sale": "4045", "fish_sale": "4050", "rabbit_sale": "4060", "training_revenue": "4070", "asset_sale": "4080",
                       "manure_sale": "4090", "hides_skins_sale": "4100", "breeding_service": "4110", "grants_subsidies": "4120",
                       "rental_income": "4130", "interest_income": "4140", "other_revenue": OTHER_REVENUE}
EXPENSE_BY_CATEGORY = {"feed": "5000", "veterinary": "5010", "livestock_acquisition": "5020", "labour": "5030", "transport": "5040",
                       "utilities": "5050", "maintenance": "5060", "equipment": "5070", "marketing": "5080", "payment_processing_fee": "5090",
                       "seed": "5100", "fertilizer": "5110", "chemicals": "5120", "fuel": "5130", "lease": "5140", "insurance": "5150",
                       "bank_charges": "5160", "mobile_money_charges": "5170", "interest_expense": "5180", "taxes_licenses": "5190",
                       "professional_fees": "5200", "communication": "5210", "packaging": "5220", "breeding_costs": "5230",
                       "other_expense": OTHER_EXPENSE}

# What the cash-flow report calls a bucket that is not a ledger category.
SPECIAL_BUCKET_LABELS = {
    "stock_purchases": "Stock bought (paid to suppliers)", "opening_balance": "Opening balance",
    "owner_capital": "Owner's capital introduced", "owner_drawings": "Owner's drawings",
    "loan_received": "Loans received", "loan_repayment": "Loan repayments (principal)", "transfer": "Transfers between accounts",
    "asset_purchases": "Assets bought (investments)", "asset_sale": "Assets sold (investments)",
}
INVESTING_BUCKETS = ("asset_purchases", "asset_sale")
FINANCING_BUCKETS = ("opening_balance", "owner_capital", "owner_drawings", "loan_received", "loan_repayment")
VOID_SALE_REFERENCE = "feedlot_sale_void"       # a credit sale cancelled by a reversal: revenue is taken back, it is not a bad debt


def bucket_label(bucket: str) -> str:
    return SPECIAL_BUCKET_LABELS.get(bucket) or bucket.replace("_", " ").capitalize()


@dataclass
class Line:
    entry_id: int
    date: date
    account: str
    debit: Decimal
    credit: Decimal
    memo: str
    source_type: str
    source_id: uuid.UUID | None
    bucket: str | None = None      # only meaningful on cash lines: what the money was for
    assignable: bool = False       # a cash line whose account a person may assign (its source did not say, or may be corrected)


class _Journal:
    def __init__(self) -> None:
        self.lines: list[Line] = []
        self._n = 0

    def post(self, on: date, memo: str, source_type: str, source_id: uuid.UUID | None,
             legs: list[tuple[str, str, Decimal, str | None]], assignable: bool = False) -> None:
        """legs: (account, 'dr' | 'cr', amount, cash_bucket). A negative amount flips the side (a reversal). The entry must
        balance; if it does not, that is a bug in this module and fails loudly rather than producing wrong accounts."""
        self._n += 1
        built: list[Line] = []
        for account, side, amount, bucket in legs:
            if amount == 0:
                continue
            debit_side = (side == "dr") == (amount > 0)
            value = abs(amount)
            built.append(Line(self._n, on, account, value if debit_side else ZERO, ZERO if debit_side else value,
                              memo[:255], source_type, source_id, bucket, assignable and account in CASH_ACCOUNTS))
        if sum((l.debit for l in built), ZERO) != sum((l.credit for l in built), ZERO):
            raise AssertionError(f"unbalanced journal entry for {source_type} {source_id}")
        self.lines.extend(built)


def revenue_account(category: str | None) -> str:
    return REVENUE_BY_CATEGORY.get(category or "", OTHER_REVENUE)


def expense_account(category: str | None) -> str:
    return EXPENSE_BY_CATEGORY.get(category or "", OTHER_EXPENSE)


# ------------------------------------------------------------------------------------------------ the journal
async def build_journal(db: AsyncSession, org_id: uuid.UUID) -> list[Line]:
    """Every journal line for the organisation, oldest first. Reports filter these by date."""
    from app.modules.identity.service import get_organization
    from app.modules.inventory.models import StockMovement
    from app.modules.payments.models import Payment
    from app.modules.procurement.models import PurchaseOrder, PurchaseOrderItem
    from app.modules.receivables.models import AccountEntry
    from app.modules.receivables.service import _CATEGORY as RECEIVABLE_CATEGORY

    tz = (await get_organization(db, org_id)).timezone
    j = _Journal()

    fts = (await db.execute(select(FinanceTransaction).where(FinanceTransaction.organization_id == org_id))).scalars().all()
    ft_by_id = {t.id: t for t in fts}
    link_of_movement = {m: t for t, m in (await db.execute(
        select(FinanceStockLink.finance_transaction_id, FinanceStockLink.stock_movement_id)
        .where(FinanceStockLink.organization_id == org_id))).all()}
    stock_use_ft_ids = set(link_of_movement.values())
    from app.modules.assets.models import Asset
    assets_by_id = {a.id: a for a in (await db.execute(select(Asset).where(Asset.organization_id == org_id))).scalars()}
    asset_links = await asset_capital.effective_links(db, org_id)

    # Which kind of account each payment went through (see the module docstring for the order of precedence).
    assignments: dict[uuid.UUID, str] = {}
    for a in (await db.execute(select(CashAccountAssignment).where(CashAccountAssignment.organization_id == org_id)
                               .order_by(CashAccountAssignment.created_at, CashAccountAssignment.id))).scalars():
        assignments[a.source_id] = a.payment_account                 # a later assignment replaces an earlier one
    receipt_method = dict((await db.execute(select(AccountEntry.id, AccountEntry.method).where(
        AccountEntry.organization_id == org_id, AccountEntry.entry_type == "payment"))).all())
    order_provider: dict[uuid.UUID, str] = {}
    for order_id, provider in (await db.execute(select(Payment.order_id, Payment.provider).where(
            Payment.organization_id == org_id, Payment.status == "successful").order_by(Payment.created_at))).all():
        order_provider[order_id] = provider
    pos = (await db.execute(select(PurchaseOrder).where(PurchaseOrder.organization_id == org_id))).scalars().all()
    po_method = {po.id: po.payment_method for po in pos}

    def account_for(source_id: uuid.UUID, method: str | None = None) -> str:
        kind = assignments.get(source_id) or METHOD_TO_ACCOUNT.get(method or "")
        return ACCOUNT_CODE.get(kind or "", UNCLASSIFIED)

    def ledger_method(t: FinanceTransaction) -> str | None:
        if t.reference_type == "account_payment":
            return receipt_method.get(t.reference_id)
        if t.reference_type == "order":
            return order_provider.get(t.reference_id)
        if t.reference_type in ("purchase_order", "purchase_order_void"):
            return po_method.get(t.reference_id)
        return None

    # 1. The finance ledger. (Expenses that came from using stock are posted below, against Inventory, not Cash.)
    for t in fts:
        if t.id in stock_use_ft_ids:
            continue
        amount = Decimal(str(t.amount))
        memo = t.description or t.category
        cash = account_for(t.id, ledger_method(t))
        if t.transaction_type == "income":
            if t.reference_type == "account_payment":      # a customer paying off what they owe: not new revenue
                j.post(t.transaction_date, memo, "ledger_collection", t.id, [(cash, "dr", amount, t.category), (AR, "cr", amount, None)], assignable=True)
            else:
                j.post(t.transaction_date, memo, "ledger_income", t.id,
                       [(cash, "dr", amount, t.category), (revenue_account(t.category), "cr", amount, None)], assignable=True)
        else:
            capital = sum((a for _, a in asset_capital.capital_split(t, asset_links.get(t.id))), ZERO)     # the part that is an investment
            if capital:
                legs = [(expense_account(t.category), "dr", amount - capital, None), (FIXED_ASSETS, "dr", capital, None),
                        (cash, "cr", capital, "asset_purchases"), (cash, "cr", amount - capital, t.category)]
            else:
                legs = [(expense_account(t.category), "dr", amount, None), (cash, "cr", amount, t.category)]
            j.post(t.transaction_date, memo, "ledger_expense", t.id, legs, assignable=True)

    # 1b. Investments: depreciation at each month end, and what a sale or write-off does to the asset.
    today = date.today()
    books = asset_capital.build_books([t for t in fts if t.id not in stock_use_ft_ids], asset_links, assets_by_id)
    for asset_id, book in books.items():
        a = assets_by_id.get(asset_id)
        label = f"{a.asset_number} {a.name}" if a is not None else "asset"
        charges, accumulated = book.schedule(today)
        for on, charge in charges:
            j.post(on, f"Depreciation: {label}", "depreciation", asset_id, [(DEPRECIATION, "dr", charge, None), (ACC_DEPRECIATION, "cr", charge, None)])
        if book.disposed_on is not None:
            j.post(max(book.disposed_on, book.first_date()), f"Disposal: {label}", "asset_disposal", asset_id,
                   [(ACC_DEPRECIATION, "dr", accumulated, None), (BOOK_VALUE_SOLD, "dr", book.cost - accumulated, None),
                    (FIXED_ASSETS, "cr", book.cost, None)])

    # 2. Receivables: credit sales (revenue when invoiced), cancelled sales and write-offs. Payments arrive via the ledger above.
    for e in (await db.execute(select(AccountEntry).where(
            AccountEntry.organization_id == org_id, AccountEntry.entry_type.in_(("charge", "writeoff"))))).scalars():
        amount = Decimal(str(e.amount))
        memo = e.description or e.entry_type
        if e.entry_type == "charge":
            category = RECEIVABLE_CATEGORY.get(e.reference_type or "manual", "other_revenue")
            j.post(e.entry_date, memo, "receivable_charge", e.id, [(AR, "dr", amount, None), (revenue_account(category), "cr", amount, None)])
        elif e.reference_type == VOID_SALE_REFERENCE:
            j.post(e.entry_date, memo, "receivable_void", e.id,
                   [(revenue_account(RECEIVABLE_CATEGORY["feedlot_sale"]), "dr", amount, None), (AR, "cr", amount, None)])
        else:
            j.post(e.entry_date, memo, "bad_debt", e.id, [(BAD_DEBTS, "dr", amount, None), (AR, "cr", amount, None)])

    # 3. Stock. Purchase orders first: which purchase movements belong to one (they are owed to the supplier).
    po_numbers: set[str] = set()
    paid: list[tuple[PurchaseOrder, Decimal]] = []
    stock_lines: dict[uuid.UUID, Decimal] = {}
    for item in (await db.execute(select(PurchaseOrderItem).join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
                                  .where(PurchaseOrder.organization_id == org_id, PurchaseOrderItem.inventory_item_id.is_not(None)))).scalars():
        stock_lines[item.purchase_order_id] = stock_lines.get(item.purchase_order_id, ZERO) + money(Decimal(str(item.quantity)) * Decimal(str(item.unit_cost)))
    for po in pos:
        po_numbers.add(po.po_number)
        if po.status == "paid" and po.paid_on and stock_lines.get(po.id, ZERO) > 0:
            paid.append((po, stock_lines[po.id]))

    movements = (await db.execute(select(StockMovement).where(StockMovement.organization_id == org_id))).scalars().all()
    for m in movements:
        qty = Decimal(str(m.quantity))
        if m.id in link_of_movement:                      # stock used up: the expense Finance shows, taken out of Inventory
            t = ft_by_id.get(link_of_movement[m.id])
            if t is not None:
                amount = Decimal(str(t.amount))
                j.post(t.transaction_date, t.description or "Stock used", "stock_use", m.id,
                       [(expense_account(t.category), "dr", amount, None), (INVENTORY, "cr", amount, None)])
            continue
        if m.unit_cost is None or qty == 0:
            continue                                      # no cost, no value to account for
        value = money(abs(qty) * Decimal(str(m.unit_cost)))
        if value == 0:
            continue
        on = ledger_date(m.moved_at, tz)
        memo = f"{m.movement_type.replace('_', ' ')} {m.reference or ''}".strip()
        if m.movement_type == "purchase_reversal":        # a reversed delivery: the supplier is no longer owed for it
            j.post(on, memo, "stock_received", m.id, [(INVENTORY, "dr", -value, None), (AP, "cr", -value, None)])
        elif qty > 0 and m.movement_type == "purchase":
            if m.reference in po_numbers:
                j.post(on, memo, "stock_received", m.id, [(INVENTORY, "dr", value, None), (AP, "cr", value, None)])
            else:
                j.post(on, memo, "stock_purchase", m.id, [(INVENTORY, "dr", value, None), (account_for(m.id), "cr", value, "stock_purchases")],
                       assignable=True)
        elif qty > 0 and m.movement_type == "opening_balance":
            j.post(on, memo, "stock_opening", m.id, [(INVENTORY, "dr", value, None), (CAPITAL, "cr", value, None)])
        elif qty > 0:                                     # a return or a positive adjustment
            j.post(on, memo, "stock_adjustment", m.id, [(INVENTORY, "dr", value, None), (STOCK_ADJUSTMENTS, "cr", value, None)])
        else:                                             # out of stock with no expense in Finance (sale, transfer, unrecorded usage)
            j.post(on, memo, "stock_adjustment", m.id, [(STOCK_ADJUSTMENTS, "dr", value, None), (INVENTORY, "cr", value, None)])

    for po, stock_total in paid:                          # the supplier is paid for the stock received on the order
        j.post(po.paid_on, f"{po.po_number} paid (stock lines)", "po_payment", po.id,
               [(AP, "dr", stock_total, None), (account_for(po.id, po.payment_method), "cr", stock_total, "stock_purchases")], assignable=True)

    # 4. Funding and transfers: the owner's money, loans, and moves between the business's own accounts.
    for q in (await db.execute(select(FinanceEquityEntry).where(FinanceEquityEntry.organization_id == org_id))).scalars():
        amount = Decimal(str(q.amount))
        memo = q.note or q.entry_type.replace("_", " ")
        legacy = q.payment_account is None                    # entered before accounts were separate: can be assigned later
        cash = account_for(q.id) if legacy else ACCOUNT_CODE[q.payment_account]
        if q.entry_type == "drawing":
            legs = [(DRAWINGS, "dr", amount, None), (cash, "cr", amount, "owner_drawings")]
        elif q.entry_type == "transfer":
            legs = [(ACCOUNT_CODE[q.to_account], "dr", amount, "transfer"), (cash, "cr", amount, "transfer")]
        elif q.entry_type == "loan_received":
            legs = [(cash, "dr", amount, "loan_received"), (LOANS, "cr", amount, None)]
        elif q.entry_type == "loan_repayment":
            legs = [(LOANS, "dr", amount, None), (cash, "cr", amount, "loan_repayment")]
        else:
            bucket = "opening_balance" if q.entry_type == "opening_balance" else "owner_capital"
            legs = [(cash, "dr", amount, bucket), (CAPITAL, "cr", amount, None)]
        j.post(q.entry_date, memo, "equity", q.id, legs, assignable=legacy)

    j.lines.sort(key=lambda l: (l.date, l.entry_id))
    return j.lines


# --------------------------------------------------------------------------------------------------- reports
def _totals(lines: list[Line], upto: date | None = None, since: date | None = None) -> dict[str, tuple[Decimal, Decimal]]:
    out: dict[str, list[Decimal]] = {}
    for l in lines:
        if (upto is not None and l.date > upto) or (since is not None and l.date < since):
            continue
        d = out.setdefault(l.account, [ZERO, ZERO])
        d[0] += l.debit
        d[1] += l.credit
    return {k: (v[0], v[1]) for k, v in out.items()}


def _row(code: str, debit: Decimal, credit: Decimal) -> dict:
    acct = ACCOUNTS[code]
    net = debit - credit
    return {"code": code, "name": acct.name, "kind": acct.kind, "debit": money(net) if net > 0 else ZERO,
            "credit": money(-net) if net < 0 else ZERO, "balance": money(net if acct.normal == "debit" else -net)}


def trial_balance(lines: list[Line], as_of: date) -> dict:
    totals = _totals(lines, upto=as_of)
    rows = [_row(code, *totals.get(code, (ZERO, ZERO))) for code in sorted(ACCOUNTS)
            if code in totals or code in (CASH, BANK, MOBILE_MONEY, AR, INVENTORY, AP, CAPITAL)]
    debit, credit = sum((r["debit"] for r in rows), ZERO), sum((r["credit"] for r in rows), ZERO)
    return {"as_of": as_of, "rows": rows, "total_debit": debit, "total_credit": credit, "balanced": debit == credit}


def income_statement(lines: list[Line], start: date, end: date, management_income: Decimal, management_expense: Decimal) -> dict:
    totals = _totals(lines, upto=end, since=start)
    revenue = [dict(_row(c, *totals[c]), amount=money(totals[c][1] - totals[c][0])) for c in sorted(totals) if ACCOUNTS[c].kind == "revenue"]
    expenses = [dict(_row(c, *totals[c]), amount=money(totals[c][0] - totals[c][1])) for c in sorted(totals) if ACCOUNTS[c].kind == "expense"]
    total_revenue = sum((r["amount"] for r in revenue), ZERO)
    total_expense = sum((r["amount"] for r in expenses), ZERO)
    net = total_revenue - total_expense

    in_range = [l for l in lines if start <= l.date <= end]
    credit_sales = sum((l.credit - l.debit for l in in_range
                        if l.source_type in ("receivable_charge", "receivable_void") and ACCOUNTS[l.account].kind == "revenue"), ZERO)
    collections = sum((l.credit - l.debit for l in in_range if l.source_type == "ledger_collection" and l.account == AR), ZERO)
    bad_debts = sum((l.debit - l.credit for l in in_range if l.account == BAD_DEBTS), ZERO)
    adjustments = sum((l.debit - l.credit for l in in_range if l.account == STOCK_ADJUSTMENTS), ZERO)
    items = [
        {"label": "Credit sales counted when invoiced (instead of when collected), net of customer collections", "amount": money(credit_sales - collections)},
        {"label": "Bad debts written off", "amount": money(-bad_debts)},
        {"label": "Stock adjustments and unrecorded usage (no expense in the management ledger)", "amount": money(-adjustments)},
    ]
    management_net = money(management_income - management_expense)
    explained = sum((i["amount"] for i in items), ZERO)
    return {
        "start_date": start, "end_date": end, "revenue": revenue, "expenses": expenses,
        "total_revenue": total_revenue, "total_expense": total_expense, "net_profit": money(net),
        "reconciliation": {"management_net": management_net, "items": items, "formal_net": money(net),
                           "unexplained": money(net - management_net - explained)},
    }


def balance_sheet(lines: list[Line], as_of: date) -> dict:
    totals = _totals(lines, upto=as_of)

    def bal(code: str, credit_normal: bool = False) -> Decimal:
        d, c = totals.get(code, (ZERO, ZERO))
        return money(c - d if credit_normal else d - c)

    earnings = money(sum((totals[c][1] - totals[c][0] for c in totals if ACCOUNTS[c].kind == "revenue"), ZERO)
                     - sum((totals[c][0] - totals[c][1] for c in totals if ACCOUNTS[c].kind == "expense"), ZERO))
    cash_codes = [c for c in CASH_ACCOUNTS if c != UNCLASSIFIED or bal(c) != 0]      # "not yet classified" only shows when it holds something
    fixed_codes = [c for c in (FIXED_ASSETS, ACC_DEPRECIATION) if c in totals]        # only once an asset is in the books
    assets = [{"code": c, "name": ACCOUNTS[c].name, "amount": bal(c)} for c in (*cash_codes, AR, INVENTORY, *fixed_codes)]
    liabilities = [{"code": c, "name": ACCOUNTS[c].name, "amount": bal(c, True)} for c in (AP, LOANS)]
    equity = [{"code": CAPITAL, "name": ACCOUNTS[CAPITAL].name, "amount": bal(CAPITAL, True)},
              {"code": DRAWINGS, "name": ACCOUNTS[DRAWINGS].name, "amount": -bal(DRAWINGS)},
              {"code": "earnings", "name": "Accumulated profit (all periods to date)", "amount": earnings}]
    total_assets = sum((r["amount"] for r in assets), ZERO)
    total_liabilities = sum((r["amount"] for r in liabilities), ZERO)
    total_equity = sum((r["amount"] for r in equity), ZERO)
    return {"as_of": as_of, "assets": assets, "liabilities": liabilities, "equity": equity,
            "total_cash_and_bank": money(sum((bal(c) for c in CASH_ACCOUNTS), ZERO)),
            "net_fixed_assets": money(bal(FIXED_ASSETS) + bal(ACC_DEPRECIATION)),
            "total_assets": total_assets, "total_liabilities": total_liabilities, "total_equity": total_equity,
            "total_liabilities_and_equity": total_liabilities + total_equity,
            "balanced": total_assets == total_liabilities + total_equity,
            "difference": total_assets - (total_liabilities + total_equity)}


def ledger(lines: list[Line], code: str, start: date, end: date) -> dict:
    acct = ACCOUNTS[code]
    sign = Decimal(1) if acct.normal == "debit" else Decimal(-1)
    opening = ZERO
    rows: list[dict] = []
    for l in lines:
        if l.account != code or l.date > end:
            continue
        delta = (l.debit - l.credit) * sign
        if l.date < start:
            opening += delta
            continue
        rows.append({"date": l.date, "memo": l.memo, "source_type": l.source_type, "source_id": l.source_id,
                     "debit": l.debit, "credit": l.credit, "_delta": delta})
    running = opening
    for r in rows:
        running += r.pop("_delta")
        r["balance"] = money(running)
    return {"code": code, "name": acct.name, "normal": acct.normal, "start_date": start, "end_date": end,
            "opening_balance": money(opening), "rows": rows, "closing_balance": money(running)}


def cash_flow(lines: list[Line], start: date, end: date) -> dict:
    opening = sum((l.debit - l.credit for l in lines if l.account in CASH_ACCOUNTS and l.date < start), ZERO)
    net_by_bucket: dict[str, Decimal] = {}
    for l in lines:
        if l.account in CASH_ACCOUNTS and start <= l.date <= end:
            key = l.bucket or "other"
            net_by_bucket[key] = net_by_bucket.get(key, ZERO) + l.debit - l.credit

    def group_of(bucket: str) -> str:
        return "financing" if bucket in FINANCING_BUCKETS else "investing" if bucket in INVESTING_BUCKETS else "operating"

    def rows(wanted, group: str):
        out = [{"bucket": b, "label": bucket_label(b), "amount": money(abs(v))}
               for b, v in sorted(net_by_bucket.items()) if group_of(b) == group and wanted(v) and v != 0]
        return sorted(out, key=lambda r: -r["amount"])

    cash_in, cash_out = rows(lambda v: v > 0, "operating"), rows(lambda v: v < 0, "operating")
    investing_in, investing_out = rows(lambda v: v > 0, "investing"), rows(lambda v: v < 0, "investing")
    financing_in, financing_out = rows(lambda v: v > 0, "financing"), rows(lambda v: v < 0, "financing")
    total_in = sum((r["amount"] for r in cash_in), ZERO)
    total_out = sum((r["amount"] for r in cash_out), ZERO)
    inv_in = sum((r["amount"] for r in investing_in), ZERO)
    inv_out = sum((r["amount"] for r in investing_out), ZERO)
    fin_in = sum((r["amount"] for r in financing_in), ZERO)
    fin_out = sum((r["amount"] for r in financing_out), ZERO)
    net_change = total_in - total_out + inv_in - inv_out + fin_in - fin_out

    by_account = []
    for code in CASH_ACCOUNTS:
        mine = [l for l in lines if l.account == code and l.date <= end]
        opening_c = sum((l.debit - l.credit for l in mine if l.date < start), ZERO)
        window = [l for l in mine if l.date >= start]
        money_in = sum((l.debit for l in window if l.bucket != "transfer"), ZERO)
        money_out = sum((l.credit for l in window if l.bucket != "transfer"), ZERO)
        t_in = sum((l.debit for l in window if l.bucket == "transfer"), ZERO)
        t_out = sum((l.credit for l in window if l.bucket == "transfer"), ZERO)
        if code == UNCLASSIFIED and not (opening_c or window):
            continue
        by_account.append({"code": code, "name": ACCOUNTS[code].name, "opening": money(opening_c), "money_in": money(money_in),
                           "money_out": money(money_out), "transfers_in": money(t_in), "transfers_out": money(t_out),
                           "closing": money(opening_c + money_in - money_out + t_in - t_out)})
    return {"start_date": start, "end_date": end, "accounts": by_account, "opening_cash": money(opening),
            "cash_in": cash_in, "cash_out": cash_out, "total_cash_in": money(total_in), "total_cash_out": money(total_out),
            "operating_net": money(total_in - total_out),
            "investing_in": investing_in, "investing_out": investing_out, "investing_net": money(inv_in - inv_out),
            "owner_in": financing_in, "owner_out": financing_out, "owner_net": money(fin_in - fin_out),
            "net_change": money(net_change), "closing_cash": money(opening + net_change)}


def cash_accounts_summary(lines: list[Line], as_of: date) -> dict:
    """Balance of each cash account, and how much is still waiting for an account to be chosen."""
    totals = _totals(lines, upto=as_of)
    waiting = [l for l in lines if l.account == UNCLASSIFIED and l.assignable and l.date <= as_of]
    accounts = []
    for code in CASH_ACCOUNTS:
        d, c = totals.get(code, (ZERO, ZERO))
        if code == UNCLASSIFIED and d == c == 0:
            continue
        accounts.append({"code": code, "name": ACCOUNTS[code].name, "balance": money(d - c)})
    return {"as_of": as_of, "accounts": accounts, "total": money(sum((a["balance"] for a in accounts), ZERO)),
            "unclassified": {"count": len(waiting), "net": money(sum((l.debit - l.credit for l in waiting), ZERO))}}


def unclassified_cash(lines: list[Line], as_of: date, limit: int = 200) -> dict:
    """Payments and receipts that did not say which account they went through, newest first. amount > 0 is money in."""
    waiting = sorted((l for l in lines if l.account == UNCLASSIFIED and l.assignable and l.source_id is not None and l.date <= as_of),
                     key=lambda l: (l.date, l.entry_id), reverse=True)
    rows = [{"source_id": l.source_id, "date": l.date, "memo": l.memo, "source_type": l.source_type,
             "kind": bucket_label(l.bucket) if l.bucket else "", "amount": money(l.debit - l.credit)} for l in waiting[:limit]]
    return {"total": len(waiting), "shown": len(rows), "net": money(sum((l.debit - l.credit for l in waiting), ZERO)), "items": rows}


def assignable_sources(lines: list[Line]) -> set[uuid.UUID]:
    return {l.source_id for l in lines if l.assignable and l.source_id is not None}


async def management_totals(db: AsyncSession, org_id: uuid.UUID, start: date, end: date) -> tuple[Decimal, Decimal]:
    """Income and expense exactly as the management Summary shows them by default (assets treated as investments), so the
    reconciliation compares like with like."""
    from app.modules.finance import service
    summary = await service.get_summary(db, org_id, start, end)
    return summary.total_income, summary.total_expense
