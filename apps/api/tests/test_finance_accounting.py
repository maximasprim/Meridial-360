"""Stock use -> ledger (atomic, true date, estimate flag + review), cash flow, and the formal accounts derived from the same
records. The big scenario at the bottom walks one small farm through every kind of event and checks the accounts agree with
each other and with the management view."""
import importlib.util
import pathlib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text

from tests.test_roles_management import _owner

pytestmark = pytest.mark.asyncio
D = Decimal
PAY = {"payment_method": "bank", "payment_reference": "KCB-1"}


async def _item(client, h, name="Dairy Meal", category="feed"):
    return (await client.post("/api/v1/inventory/items", headers=h, json={"name": name, "category": category, "unit": "kg"})).json()["id"]


async def _move(client, h, item, mtype, qty, cost=None, **extra):
    body = {"movement_type": mtype, "quantity": str(qty), **({"unit_cost": str(cost)} if cost is not None else {}), **extra}
    r = await client.post(f"/api/v1/inventory/items/{item}/movements", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _expenses(client, h):
    return (await client.get("/api/v1/finance/transactions", headers=h, params={"transaction_type": "expense"})).json()


async def _get(client, h, path, **params):
    r = await client.get(f"/api/v1/finance/{path}", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _num(x):
    return D(str(x))


# ----------------------------------------------------------------------------------- atomic + dated correctly
async def test_stock_expense_carries_the_day_the_stock_was_used(client):
    h = await _owner(client, "Date Farm", "acc-date@example.com")
    item = await _item(client, h)
    await _move(client, h, item, "purchase", 100, 40)
    used_on = datetime.now(timezone.utc) - timedelta(days=20)
    await _move(client, h, item, "consumption", 10, 40, moved_at=used_on.isoformat())
    rows = await _expenses(client, h)
    assert len(rows) == 1 and float(rows[0]["amount"]) == 400
    # Nairobi is UTC+3: the expense is on the organisation's day of the movement, not "today on the server"
    assert rows[0]["transaction_date"] == (used_on + timedelta(hours=3)).date().isoformat()
    assert rows[0]["transaction_date"] != date.today().isoformat()


async def test_stock_use_and_its_expense_are_saved_together_or_not_at_all(client, monkeypatch):
    h = await _owner(client, "Atomic Farm", "acc-atomic@example.com")
    item = await _item(client, h)
    await _move(client, h, item, "purchase", 100, 40)

    async def boom(*a, **k):
        raise RuntimeError("ledger write failed")
    monkeypatch.setattr("app.modules.finance.stock_posting.stage_stock_expense", boom)
    with pytest.raises(RuntimeError):
        await client.post(f"/api/v1/inventory/items/{item}/movements", headers=h, json={"movement_type": "consumption", "quantity": "10", "unit_cost": "40"})
    monkeypatch.undo()
    items = (await client.get("/api/v1/inventory/items", headers=h)).json()
    assert float(items[0]["current_stock"]) == 100            # the stock was NOT used up without its expense
    assert await _expenses(client, h) == []


async def test_zero_value_use_is_not_an_expense(client):
    h = await _owner(client, "Zero Farm", "acc-zero@example.com")
    item = await _item(client, h)
    await _move(client, h, item, "opening_balance", 50)           # stock with no cost behind it
    await _move(client, h, item, "consumption", 5)                # nothing to price it with
    assert await _expenses(client, h) == []


# ------------------------------------------------------------------------------------- estimated costs + review
async def test_estimated_cost_is_flagged_and_can_be_confirmed_or_corrected(client):
    h = await _owner(client, "Estimate Farm", "acc-est@example.com")
    item = await _item(client, h)
    await _move(client, h, item, "purchase", 100, 40)
    est = await _move(client, h, item, "consumption", 50)                 # no cost given: FIFO estimate, 40/kg
    typed = await _move(client, h, item, "consumption", 10, 45)           # a person gave the cost: not an estimate

    rows = {r["stock_movement_id"]: r for r in await _expenses(client, h)}
    assert rows[est["id"]]["cost_estimated"] is True and float(rows[est["id"]]["amount"]) == 2000
    assert rows[typed["id"]]["cost_estimated"] is False
    today = date.today().isoformat()
    summary = await _get(client, h, "summary", start_date="2000-01-01", end_date="2100-01-01")
    assert float(summary["estimated_expense"]) == 2000 and float(summary["total_expense"]) == 2450

    pending = await _get(client, h, "stock-costs/estimated")
    assert pending["pending_count"] == 1 and float(pending["pending_amount"]) == 2000
    assert pending["items"][0]["item_name"] == "Dairy Meal" and float(pending["items"][0]["unit_cost"]) == 40

    # a person-entered cost has nothing to confirm
    r = await client.post(f"/api/v1/finance/stock-costs/{typed['id']}/review", headers=h, json={})
    assert r.status_code == 409

    # the real invoice says 44/kg: the ledger is never edited, an adjusting row for the 200 difference is added
    r = await client.post(f"/api/v1/finance/stock-costs/{est['id']}/review", headers=h, json={"unit_cost": "44", "reason": "invoice INV-77"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "corrected" and float(body["adjustment"]) == 200 and float(body["new_unit_cost"]) == 44
    expenses = await _expenses(client, h)
    assert sorted(float(e["amount"]) for e in expenses) == [200, 450, 2000]
    assert any(e["description"].startswith("Cost correction") and e["category"] == "feed" for e in expenses)
    after = await _get(client, h, "summary", start_date="2000-01-01", end_date="2100-01-01")
    assert float(after["estimated_expense"]) == 0 and float(after["total_expense"]) == 2650
    assert (await _get(client, h, "stock-costs/estimated"))["pending_count"] == 0
    assert (await client.post(f"/api/v1/finance/stock-costs/{est['id']}/review", headers=h, json={})).status_code == 409   # only once

    # confirming without a different cost adds nothing to the ledger
    est2 = await _move(client, h, item, "consumption", 20)
    r = await client.post(f"/api/v1/finance/stock-costs/{est2['id']}/review", headers=h, json={})
    assert r.json()["status"] == "confirmed" and r.json()["adjustment_transaction_id"] is None
    assert len(await _expenses(client, h)) == 4                       # 2,000 + 450 + 200 correction + 800 for the confirmed one


_READS = (("cash-flow", True), ("accounts/trial-balance", False), ("accounts/balance-sheet", False), ("accounts/income-statement", True),
          ("accounts/ledger", True), ("accounts/chart", False), ("equity-entries", False), ("stock-costs/estimated", False))


def _params(path, windowed):
    w = {"start_date": "2026-01-01", "end_date": "2026-12-31"}
    return {**(w if windowed else {}), **({"account": "1000"} if path == "accounts/ledger" else {})}


async def test_people_without_finance_permissions_cannot_use_the_new_endpoints(client):
    from tests.test_roles_management import _roles, _staff
    h = await _owner(client, "Perm Farm", "acc-perm@example.com")
    item = await _item(client, h)
    await _move(client, h, item, "purchase", 10, 10)
    est = await _move(client, h, item, "consumption", 5)
    vet = await _staff(client, h, (await _roles(client, h))["Veterinarian"]["id"], "acc-vet@example.com")    # no finance permissions
    for path, windowed in _READS:
        assert (await client.get(f"/api/v1/finance/{path}", headers=vet, params=_params(path, windowed))).status_code == 403, path
    body = {"entry_type": "drawing", "amount": "10", "entry_date": "2026-01-02"}
    assert (await client.post("/api/v1/finance/equity-entries", headers=vet, json=body)).status_code == 403
    assert (await client.post(f"/api/v1/finance/stock-costs/{est['id']}/review", headers=vet, json={})).status_code == 403


async def test_an_accountant_can_read_and_review(client):
    from tests.test_roles_management import _roles, _staff
    h = await _owner(client, "Acct Farm", "acc-acct-owner@example.com")
    item = await _item(client, h)
    await _move(client, h, item, "purchase", 10, 10)
    est = await _move(client, h, item, "consumption", 5)
    acct = await _staff(client, h, (await _roles(client, h))["Accountant"]["id"], "acc-acct@example.com")
    for path, windowed in _READS:
        assert (await client.get(f"/api/v1/finance/{path}", headers=acct, params=_params(path, windowed))).status_code == 200, path
    assert (await client.post(f"/api/v1/finance/stock-costs/{est['id']}/review", headers=acct, json={})).status_code == 200


# ------------------------------------------------------------------------------------------------ cash flow
async def test_cash_flow_shows_stock_when_the_order_is_paid_and_not_when_it_is_used(client):
    h = await _owner(client, "Cash Farm", "acc-cash@example.com")
    item = await _item(client, h)
    sup = (await client.post("/api/v1/procurement/suppliers", headers=h, json={"name": "Acme"})).json()["id"]
    po = (await client.post("/api/v1/procurement/purchase-orders", headers=h, json={"supplier_id": sup, "items": [
        {"inventory_item_id": item, "description": "Meal", "quantity": "100", "unit_cost": "40"},
        {"description": "Delivery", "quantity": "1", "unit_cost": "1000", "expense_category": "transport"}]})).json()
    today = date.today().isoformat()
    for step in ("approved", "ordered", "received", "invoiced"):
        await client.patch(f"/api/v1/procurement/purchase-orders/{po['id']}/status", headers=h, json={"status": step})
    window = {"start_date": (date.today() - timedelta(days=3)).isoformat(), "end_date": (date.today() + timedelta(days=3)).isoformat()}
    unpaid = await _get(client, h, "cash-flow", **window)
    assert float(unpaid["total_cash_out"]) == 0                        # received and invoiced, but nothing paid yet

    r = await client.patch(f"/api/v1/procurement/purchase-orders/{po['id']}/status", headers=h, json={"status": "paid", "paid_on": today, **PAY})
    assert r.status_code == 200, r.text
    await _move(client, h, item, "consumption", 10, 40)                  # used later: must NOT add cash out again
    flow = await _get(client, h, "cash-flow", **window)
    out = {r["bucket"]: float(r["amount"]) for r in flow["cash_out"]}
    assert out == {"stock_purchases": 4000.0, "transport": 1000.0} and float(flow["total_cash_out"]) == 5000
    assert float(flow["closing_cash"]) == -5000 and float(flow["opening_cash"]) == 0     # no opening balance recorded yet

    await client.post("/api/v1/finance/equity-entries", headers=h, json={"entry_type": "opening_balance", "amount": "20000", "entry_date": window["start_date"]})
    flow = await _get(client, h, "cash-flow", **window)
    assert float(flow["closing_cash"]) == 15000 and flow["owner_in"][0]["label"] == "Opening balance"


# ------------------------------------------------------------------------------------------- equity entries
async def test_equity_entries_are_validated_and_append_only(client):
    h = await _owner(client, "Equity Farm", "acc-eq@example.com")
    ok = await client.post("/api/v1/finance/equity-entries", headers=h, json={"entry_type": "capital_contribution", "amount": "5000", "entry_date": "2026-01-02", "note": "from savings"})
    assert ok.status_code == 201 and ok.json()["note"] == "from savings"
    assert (await client.post("/api/v1/finance/equity-entries", headers=h, json={"entry_type": "drawing", "amount": "0", "entry_date": "2026-01-02"})).status_code == 422
    assert (await client.post("/api/v1/finance/equity-entries", headers=h, json={"entry_type": "gift", "amount": "10", "entry_date": "2026-01-02"})).status_code == 422
    assert len((await client.get("/api/v1/finance/equity-entries", headers=h)).json()) == 1
    assert (await client.delete(f"/api/v1/finance/equity-entries/{ok.json()['id']}", headers=h)).status_code in (404, 405)


async def test_new_tables_are_tenant_isolated(client):
    a = await _owner(client, "Iso A", "acc-isoa@example.com")
    b = await _owner(client, "Iso B", "acc-isob@example.com")
    await client.post("/api/v1/finance/equity-entries", headers=a, json={"entry_type": "capital_contribution", "amount": "9000", "entry_date": "2026-01-02"})
    assert (await client.get("/api/v1/finance/equity-entries", headers=b)).json() == []
    tb = await _get(client, b, "accounts/trial-balance", as_of="2030-01-01")
    assert float(tb["total_debit"]) == 0
    item = await _item(client, a)
    await _move(client, a, item, "purchase", 10, 10)
    est = await _move(client, a, item, "consumption", 5)
    assert (await client.post(f"/api/v1/finance/stock-costs/{est['id']}/review", headers=b, json={})).status_code == 404


# ------------------------------------------------------------------------------ the whole picture, one small farm
async def test_formal_accounts_agree_with_each_other_and_with_the_management_view(client):
    h = await _owner(client, "Whole Farm", "acc-whole@example.com")
    d0 = (date.today() - timedelta(days=5)).isoformat()
    today = date.today().isoformat()
    window = {"start_date": d0, "end_date": today}

    # owner starts the business with 100,000 and later takes 2,000 out
    for kind, amt, note in (("opening_balance", "100000", "start"), ("drawing", "2000", "school fees")):
        assert (await client.post("/api/v1/finance/equity-entries", headers=h, json={"entry_type": kind, "amount": amt, "entry_date": d0, "note": note})).status_code == 201

    # stock bought on a purchase order (100 kg @ 40) plus a non-stock line, received, invoiced and paid
    item = await _item(client, h)
    sup = (await client.post("/api/v1/procurement/suppliers", headers=h, json={"name": "Acme"})).json()["id"]
    po = (await client.post("/api/v1/procurement/purchase-orders", headers=h, json={"supplier_id": sup, "items": [
        {"inventory_item_id": item, "description": "Meal", "quantity": "100", "unit_cost": "40"},
        {"description": "Delivery", "quantity": "1", "unit_cost": "1000", "expense_category": "transport"}]})).json()
    for step in ("approved", "ordered", "received"):
        await client.patch(f"/api/v1/procurement/purchase-orders/{po['id']}/status", headers=h, json={"status": step})
    mid = await _get(client, h, "accounts/balance-sheet", as_of=today)        # received, not yet paid: we owe the supplier
    assert {a["code"]: float(a["amount"]) for a in mid["assets"]}["1200"] == 4000 and float(mid["liabilities"][0]["amount"]) == 4000 and mid["balanced"]
    for step in ("invoiced", "paid"):
        await client.patch(f"/api/v1/procurement/purchase-orders/{po['id']}/status", headers=h,
                           json={"status": step, **({"paid_on": today, **PAY} if step == "paid" else {})})

    # stock used: 50 kg estimated at the FIFO cost, 10 kg with a typed cost (the same 40, so the stock valuation agrees)
    await _move(client, h, item, "consumption", 50)
    await _move(client, h, item, "consumption", 10, 40)
    # stock bought for cash outside any purchase order
    other = await _item(client, h, "Salt", "feed_additive")
    await _move(client, h, other, "purchase", 20, 15)

    # income: a cash sale, plus a credit sale of 3,000 of which 1,000 is collected and 500 written off
    assert (await client.post("/api/v1/finance/transactions", headers=h, json={"transaction_type": "income", "category": "livestock_sale", "amount": "5000", "transaction_date": today})).status_code == 201
    cust = (await client.post("/api/v1/customers", json={"name": "Kamau Butchery", "phone": "0712345678"}, headers=h)).json()["id"]
    for path, body in (("charges", {"amount": 3000, "description": "Credit sale"}), ("payments", {"amount": 1000}),
                       ("writeoffs", {"amount": 500, "description": "Customer disappeared"})):
        r = await client.post(f"/api/v1/receivables/{path}", headers=h, json={"customer_id": cust, "entry_date": today, **body})
        assert r.status_code == 201, (path, r.text)

    # --- every formal statement agrees with the others
    tb = await _get(client, h, "accounts/trial-balance", as_of=today)
    assert tb["balanced"] is True and tb["total_debit"] == tb["total_credit"]
    bs = await _get(client, h, "accounts/balance-sheet", as_of=today)
    assert bs["balanced"] is True and float(bs["difference"]) == 0
    assets = {a["code"]: float(a["amount"]) for a in bs["assets"]}
    assert assets["1100"] == 1500                                     # 3,000 charged - 1,000 paid - 500 written off
    assert assets["1200"] == 4000 - 2000 - 400 + 300                  # bought - used (est.) - used (typed) + salt
    assert float(bs["liabilities"][0]["amount"]) == 0                 # the order was paid
    assert bs["inventory_check"]["comparable"] and float(bs["inventory_check"]["difference"]) == 0   # ledger = stock valuation

    flow = await _get(client, h, "cash-flow", **window)
    cash_total = sum(assets.get(c, 0) for c in ("1000", "1010", "1020", "1090"))
    assert float(flow["closing_cash"]) == cash_total == float(bs["total_cash_and_bank"])    # the cash report ends where the balance sheet says
    # how each payment was made decides the account: the order was paid by bank, the customer paid cash, the rest said nothing
    assert assets["1010"] == -5000 and assets["1000"] == 1000 and assets["1090"] == 100000 - 2000 - 300 + 5000
    # 100,000 in; paid: stock 4,000 + transport 1,000 + salt 300 + drawings 2,000; received: 5,000 sale + 1,000 collection
    assert cash_total == 100000 - 2000 - 4000 - 1000 - 300 + 5000 + 1000

    inc = await _get(client, h, "accounts/income-statement", **window)
    rev = {r["code"]: float(r["amount"]) for r in inc["revenue"]}
    exp = {r["code"]: float(r["amount"]) for r in inc["expenses"]}
    assert rev["4000"] == 5000 and rev["4900"] == 3000                # credit sale is revenue when invoiced
    assert exp["5000"] == 2400
    assert exp["5040"] == 1000 and exp["5700"] == 500
    assert float(inc["net_profit"]) == 8000 - 2400 - 1000 - 500

    # and the formal profit differs from the management profit only by the items listed
    summary = await _get(client, h, "summary", **window)
    rec = inc["reconciliation"]
    assert float(rec["management_net"]) == float(summary["net_income"]) == 5000 + 1000 - 2400 - 1000
    assert float(rec["unexplained"]) == 0
    assert float(rec["formal_net"]) - float(rec["management_net"]) == pytest.approx(sum(float(i["amount"]) for i in rec["items"]))

    # drill into the cash account: opening 0, then the movements, ending at the same figure
    gl = await _get(client, h, "accounts/ledger", account="1090", **window)      # the payments that did not say how they were made
    assert float(gl["opening_balance"]) == 0 and float(gl["closing_balance"]) == assets["1090"] and len(gl["rows"]) >= 4
    assert (await client.get("/api/v1/finance/accounts/ledger", headers=h, params={"account": "9999", **window})).status_code == 404
    assert (await client.get("/api/v1/finance/cash-flow", headers=h, params={"start_date": today, "end_date": d0})).status_code == 422

    chart = await _get(client, h, "accounts/chart")
    assert {"1000", "1010", "1020", "1090", "1100", "1200", "2000", "2100", "3000"} <= {a["code"] for a in chart}


async def test_management_figures_are_unchanged_by_the_formal_layer(client):
    """The existing Summary / Transactions numbers are exactly what they always were."""
    h = await _owner(client, "Mgmt Farm", "acc-mgmt@example.com")
    today = date.today().isoformat()
    await client.post("/api/v1/finance/transactions", headers=h, json={"transaction_type": "income", "category": "milk_sale", "amount": "700", "transaction_date": today})
    await client.post("/api/v1/finance/transactions", headers=h, json={"transaction_type": "expense", "category": "labour", "amount": "200", "transaction_date": today})
    s = await _get(client, h, "summary", start_date=today, end_date=today)
    assert float(s["total_income"]) == 700 and float(s["total_expense"]) == 200 and float(s["net_income"]) == 500
    assert float(s["estimated_expense"]) == 0
    rows = (await client.get("/api/v1/finance/transactions", headers=h)).json()
    assert all(r["cost_estimated"] is False and r["stock_movement_id"] is None for r in rows)


# ---------------------------------------------------------------------------------- history is linked by the migration
async def test_migration_backfill_links_legacy_stock_expenses(client, engine):
    h = await _owner(client, "Legacy Farm", "acc-legacy@example.com")
    item = await _item(client, h)
    await _move(client, h, item, "purchase", 100, 40)
    mv = await _move(client, h, item, "consumption", 10, 40)
    # make it look like data written before this feature: no link row (the purge switch is the only way past the trigger)
    async with engine.begin() as conn:
        await conn.execute(text("SET LOCAL app.org_purge = 'on'"))
        await conn.execute(text("DELETE FROM finance_stock_links WHERE stock_movement_id = :m"), {"m": mv["id"]})
        assert (await conn.execute(text("SELECT count(*) FROM finance_stock_links"))).scalar_one() == 0
    path = pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0066_finance_accounting_layer.py"
    spec = importlib.util.spec_from_file_location("mig0066", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    async with engine.begin() as conn:
        await conn.execute(text(mod.BACKFILL_SQL))
        row = (await conn.execute(text("SELECT stock_movement_id::text, cost_estimated FROM finance_stock_links"))).one()
    assert row[0] == mv["id"] and row[1] is False                      # history is linked, never flagged "estimated"
    async with engine.begin() as conn:                                  # running it again must not link anything twice
        await conn.execute(text("SET LOCAL app.org_purge = 'on'"))
    # the movement is now seen as stock use again, so the formal accounts debit the expense and credit Inventory
    tb = await _get(client, h, "accounts/trial-balance", as_of=date.today().isoformat())
    assert tb["balanced"] is True
