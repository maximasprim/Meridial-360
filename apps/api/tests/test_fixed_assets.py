"""Assets you keep for years are investments: capitalised, depreciated, and when sold they give a gain or loss."""
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.assets.service import depreciated_value
from app.modules.finance.asset_capital import AssetBook
from tests.test_roles_management import _owner, _roles, _staff

pytestmark = pytest.mark.asyncio
TODAY = date.today().isoformat()
ALL_TIME = {"start_date": "2020-01-01", "end_date": "2100-01-01"}
D = Decimal


def _acc(cost, start, life, salvage, on):
    """Accumulated depreciation on a day by the Assets module's own formula (what the books must agree with)."""
    value = depreciated_value(SimpleNamespace(acquisition_cost=D(cost), acquisition_date=start, useful_life_years=life,
                                              salvage_value=D(salvage)), on)
    return D(cost) - value


async def _get(client, h, path, **params):
    r = await client.get(f"/api/v1/finance/{path}", headers=h, params=params)
    assert r.status_code == 200, (path, r.text)
    return r.json()


async def _asset(client, h, name="MF 275 Tractor", asset_type="tractor", cost="1200000", on="2025-01-01", life=10, salvage="0", record=True):
    body = {"name": name, "asset_type": asset_type, "acquisition_date": on, "acquisition_cost": cost, "record_in_finance": record,
            **({"useful_life_years": life} if life else {}), **({"salvage_value": salvage} if salvage is not None else {})}
    r = await client.post("/api/v1/assets", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _by_code(rows):
    return {r["code"]: float(r["amount"]) for r in rows}


async def _balanced(client, h, as_of=TODAY):
    assert (await _get(client, h, "accounts/trial-balance", as_of=as_of))["balanced"] is True
    bs = await _get(client, h, "accounts/balance-sheet", as_of=as_of)
    assert bs["balanced"] is True
    return bs


# ----------------------------------------------------------------------- the schedule itself (no database)
def test_the_schedule_charges_every_month_end_and_adds_up_to_the_depreciable_amount():
    book = AssetBook(asset_id=None, cost=D("120000"), start=date(2025, 1, 15), life_years=5, salvage=D("0"), disposed_on=None,
                     caps=[(date(2025, 1, 15), D("120000"))])
    charges, total = book.schedule(today=date(2040, 1, 1))
    assert total == D("120000.00") == sum((c for _, c in charges), D("0"))               # fully depreciated, to the cent
    assert all((on + timedelta(days=1)).day == 1 for on, _ in charges)                       # every charge is on a month end
    assert charges[0][0] == date(2025, 1, 31) and len({on for on, _ in charges}) == len(charges)   # month ends, once each
    assert all(c > 0 for _, c in charges) and charges[-1][0] < date(2030, 3, 1)                      # stops when fully depreciated


def test_a_disposal_stops_depreciation_on_the_day_and_matches_the_assets_own_figure():
    book = AssetBook(asset_id=None, cost=D("1000000"), start=date(2024, 1, 1), life_years=10, salvage=D("100000"),
                     disposed_on=date(2025, 7, 15), caps=[(date(2024, 1, 1), D("1000000"))])
    charges, total = book.schedule(today=date(2026, 12, 11))
    assert charges[-1][0] == date(2025, 7, 15) and charges[-2][0] == date(2025, 6, 30)             # month ends, then the stub to the day
    assert total == _acc("1000000", date(2024, 1, 1), 10, "100000", date(2025, 7, 15))             # same as the Assets page
    assert sum((c for _, c in charges), D("0")) == total


def test_no_useful_life_means_no_depreciation_and_a_disposal_before_the_start_charges_nothing():
    land = AssetBook(asset_id=None, cost=D("5000000"), start=date(2024, 1, 1), life_years=None, salvage=D("0"), disposed_on=None,
                     caps=[(date(2024, 1, 1), D("5000000"))])
    assert land.schedule(today=date(2026, 12, 11)) == ([], D("0"))
    early = AssetBook(asset_id=None, cost=D("100"), start=date(2025, 6, 1), life_years=5, salvage=D("0"), disposed_on=date(2025, 5, 1),
                      caps=[(date(2025, 6, 1), D("100"))])
    assert early.schedule(today=date(2026, 12, 11)) == ([], D("0"))


# ------------------------------------------------------------------- buying: an investment, not an expense
async def test_a_recorded_purchase_is_an_investment_and_is_depreciated(client):
    h = await _owner(client, "Invest Farm", "fa-invest@example.com")
    await _asset(client, h)                                           # 1,200,000 tractor, 10 years, from 2025-01-01
    window = {"start_date": "2025-01-01", "end_date": "2025-12-31"}

    # management view: an investment is not an expense - depreciation takes its place, and the purchase is shown for information
    acc_dec = float(_acc("1200000", date(2025, 1, 1), 10, "0", date(2025, 12, 31)))
    s = await _get(client, h, "summary", **window)
    assert "equipment" not in s["expense_by_category"] and float(s["capital_purchases"]) == 1200000
    assert float(s["expense_by_category"]["depreciation"]) == pytest.approx(acc_dec, abs=0.01)
    assert float(s["total_expense"]) == pytest.approx(acc_dec, abs=0.01) and s["investments_as_expenses"] is False
    # ... and the old way (the whole purchase as an expense) is still there on request
    old = await _get(client, h, "summary", investments_as_expenses="true", **window)
    assert old["investments_as_expenses"] is True and float(old["total_expense"]) == 1200000
    assert float(old["expense_by_category"]["equipment"]) == 1200000 and "depreciation" not in old["expense_by_category"]

    # formal books: no expense for the purchase; depreciation instead, and a fixed asset on the balance sheet
    inc = await _get(client, h, "accounts/income-statement", **window)
    names = {r["name"]: float(r["amount"]) for r in inc["expenses"]}
    assert "Equipment" not in names
    assert names["Depreciation"] == pytest.approx(acc_dec, abs=0.01)
    rec = inc["reconciliation"]
    assert float(rec["unexplained"]) == 0
    # both views treat the asset the same way now, so assets add nothing to the list of differences
    assert not any("sset" in i["label"] or "epreciation" in i["label"] for i in rec["items"])
    assert float(rec["management_net"]) == float(rec["formal_net"]) == pytest.approx(-acc_dec, abs=0.01)

    bs = await _balanced(client, h, "2026-06-30")
    assets = _by_code(bs["assets"])
    expected = float(_acc("1200000", date(2025, 1, 1), 10, "0", date(2026, 6, 30)))
    assert assets["1500"] == 1200000 and assets["1510"] == pytest.approx(-expected, abs=0.01)
    assert float(bs["net_fixed_assets"]) == pytest.approx(1200000 - expected, abs=0.01)

    reg = await _get(client, h, "fixed-assets", as_of="2026-06-30")
    row = reg["assets"][0]
    assert float(row["cost"]) == 1200000 and float(row["accumulated_depreciation"]) == pytest.approx(expected, abs=0.01)
    assert float(reg["total_net_book_value"]) == float(bs["net_fixed_assets"]) and reg["not_in_books"] == []   # register = balance sheet


async def test_land_is_an_investment_that_never_depreciates(client):
    h = await _owner(client, "Land Farm", "fa-land@example.com")
    await _asset(client, h, "North paddock", "land_parcel", cost="5000000", life=None, salvage=None)
    bs = await _balanced(client, h)
    assets = _by_code(bs["assets"])
    assert assets["1500"] == 5000000 and "1510" not in assets            # nothing to depreciate, so no accumulated depreciation
    assert (await _get(client, h, "fixed-assets", as_of=TODAY))["assets"][0]["depreciated"] is False


async def test_an_asset_whose_purchase_is_not_recorded_is_listed_not_hidden(client):
    h = await _owner(client, "Missing Farm", "fa-missing@example.com")
    asset = await _asset(client, h, record=False)
    reg = await _get(client, h, "fixed-assets", as_of=TODAY)
    assert reg["assets"] == [] and [m["asset_id"] for m in reg["not_in_books"]] == [asset["id"]]
    assert "1500" not in _by_code((await _balanced(client, h))["assets"])
    # recording the purchase puts it in the books
    assert (await client.post(f"/api/v1/assets/{asset['id']}/record-purchase", headers=h)).status_code == 200
    reg = await _get(client, h, "fixed-assets", as_of=TODAY)
    assert len(reg["assets"]) == 1 and reg["not_in_books"] == []
    assert _by_code((await _balanced(client, h))["assets"])["1500"] == 1200000


# ---------------------------------------------------------------------------- selling: a gain or a loss
async def test_a_sale_removes_the_asset_and_leaves_a_gain_that_matches_the_assets_page(client):
    h = await _owner(client, "Sale Farm", "fa-sale@example.com")
    asset = await _asset(client, h, cost="1000000", on="2024-01-01", life=10, salvage="100000")
    r = await client.post(f"/api/v1/assets/{asset['id']}/dispose", headers=h, json={"method": "sold", "proceeds": "800000", "disposed_on": "2025-07-15"})
    assert r.status_code == 200, r.text
    acc = float(_acc("1000000", date(2024, 1, 1), 10, "100000", date(2025, 7, 15)))
    book_value = 1000000 - acc

    bs = await _balanced(client, h)
    assets = _by_code(bs["assets"])
    assert assets["1500"] == 0 and assets["1510"] == 0                       # the asset and its depreciation are gone
    inc = await _get(client, h, "accounts/income-statement", **ALL_TIME)
    revenue = {r["name"]: float(r["amount"]) for r in inc["revenue"]}
    expenses = {r["name"]: float(r["amount"]) for r in inc["expenses"]}
    assert revenue["Proceeds from asset sales"] == 800000
    assert expenses["Book value of assets sold or written off"] == pytest.approx(book_value, abs=0.01)
    assert expenses["Depreciation"] == pytest.approx(acc, abs=0.01)           # depreciation stopped on the day of the sale
    assert float(inc["reconciliation"]["unexplained"]) == 0

    gain = (await _get(client, h, "accounts/income-statement", **ALL_TIME))["asset_disposals"]
    assert len(gain["items"]) == 1 and float(gain["items"][0]["proceeds"]) == 800000
    assert float(gain["items"][0]["book_value"]) == pytest.approx(book_value, abs=0.01)
    on_the_assets_page = float((await client.get(f"/api/v1/assets/{asset['id']}", headers=h)).json()["disposal_gain_loss"])
    assert float(gain["net_gain_loss"]) == pytest.approx(on_the_assets_page, abs=0.01)   # the books and the Assets page agree

    s = await _get(client, h, "summary", **ALL_TIME)          # management: the proceeds are income, the asset's book value sets against it
    assert float(s["asset_sale_proceeds"]) == 800000 and float(s["income_by_category"]["asset_sale"]) == 800000
    assert float(s["expense_by_category"]["asset_book_value_sold"]) == pytest.approx(book_value, abs=0.01)
    assert float(s["expense_by_category"]["depreciation"]) == pytest.approx(acc, abs=0.01)
    assert float(s["net_income"]) == pytest.approx(float(inc["net_profit"]), abs=0.01)        # management and formal profit are the same number
    assert float(inc["net_profit"]) == pytest.approx(800000 - 1000000, abs=0.01)              # over its life the asset cost 1,000,000 and brought in 800,000
    old = await _get(client, h, "summary", investments_as_expenses="true", **ALL_TIME)     # the old way: purchase in full, no depreciation
    assert float(old["total_expense"]) == 1000000 and float(old["net_income"]) == pytest.approx(800000 - 1000000, abs=0.01)


async def test_a_scrapped_asset_is_a_loss_of_its_book_value_with_no_revenue(client):
    h = await _owner(client, "Scrap Farm", "fa-scrap@example.com")
    asset = await _asset(client, h, cost="600000", on="2024-01-01", life=5, salvage="0")
    assert (await client.post(f"/api/v1/assets/{asset['id']}/dispose", headers=h, json={"method": "scrapped", "disposed_on": "2025-01-01"})).status_code == 200
    await _balanced(client, h)
    inc = await _get(client, h, "accounts/income-statement", **ALL_TIME)
    assert inc["revenue"] == []
    loss = float(inc["asset_disposals"]["items"][0]["gain_loss"])
    assert loss < 0 and loss == pytest.approx(-float(inc["asset_disposals"]["items"][0]["book_value"]), abs=0.01)
    assert float(inc["net_profit"]) == pytest.approx(-600000, abs=0.01)       # all of it ended up expensed, through depreciation and the write-off
    s = await _get(client, h, "summary", **ALL_TIME)
    assert float(s["net_income"]) == pytest.approx(-600000, abs=0.01)         # and the management view says the same


# ---------------------------------------------------------- assets bought on an order: link the existing expense
async def _paid_equipment_order(client, h, amount="500000"):
    sup = (await client.post("/api/v1/procurement/suppliers", headers=h, json={"name": "Agro Machines"})).json()["id"]
    po = (await client.post("/api/v1/procurement/purchase-orders", headers=h, json={"supplier_id": sup, "items": [
        {"description": "Equipment", "quantity": "1", "unit_cost": amount, "expense_category": "equipment"}]})).json()
    for step in ("approved", "ordered", "received", "invoiced"):
        await client.patch(f"/api/v1/procurement/purchase-orders/{po['id']}/status", headers=h, json={"status": step})
    r = await client.patch(f"/api/v1/procurement/purchase-orders/{po['id']}/status", headers=h,
                           json={"status": "paid", "paid_on": TODAY, "payment_method": "bank", "payment_reference": "KCB-9"})
    assert r.status_code == 200, r.text


async def test_an_equipment_expense_from_an_order_can_be_linked_to_its_assets(client):
    h = await _owner(client, "Link Farm", "fa-link@example.com")
    await _paid_equipment_order(client, h)
    a = await _asset(client, h, "Pump", "pump", cost="300000", on=TODAY, life=5, record=False)
    b = await _asset(client, h, "Generator", "generator", cost="200000", on=TODAY, life=5, record=False)

    cands = await _get(client, h, "fixed-assets/expense-candidates")
    assert len(cands) == 1 and float(cands[0]["remaining"]) == 500000
    txn = cands[0]["finance_transaction_id"]
    link = lambda asset, amount: client.post("/api/v1/finance/fixed-assets/links", headers=h,
                                              json={"finance_transaction_id": txn, "asset_id": asset, "amount": amount})

    # part of it: the rest stays an expense, in both views
    assert (await link(a["id"], "300000")).status_code == 200
    bs = await _balanced(client, h)
    assert _by_code(bs["assets"])["1500"] == 300000
    inc = await _get(client, h, "accounts/income-statement", **ALL_TIME)
    assert {r["name"]: float(r["amount"]) for r in inc["expenses"]}["Equipment"] == 200000
    assert float(inc["reconciliation"]["unexplained"]) == 0
    mgmt = await _get(client, h, "summary", **ALL_TIME)
    assert float(mgmt["expense_by_category"]["equipment"]) == 200000 and float(mgmt["capital_purchases"]) == 300000   # only the part left unlinked
    flow = await _get(client, h, "cash-flow", start_date=TODAY, end_date=TODAY)
    assert {r["label"]: float(r["amount"]) for r in flow["investing_out"]} == {"Assets bought (investments)": 300000.0}
    assert {r["label"]: float(r["amount"]) for r in flow["cash_out"]} == {"Equipment": 200000.0}      # operating: only what is left
    assert float(flow["investing_net"]) == -300000 and float(flow["total_cash_out"]) == 200000

    # more than is left is refused; the rest goes to the other asset
    assert (await link(b["id"], "250000")).status_code == 422
    assert (await link(b["id"], "200000")).status_code == 200
    assert (await _get(client, h, "fixed-assets/expense-candidates")) == []                              # fully linked
    assert _by_code((await _balanced(client, h))["assets"])["1500"] == 500000
    assert float((await _get(client, h, "cash-flow", start_date=TODAY, end_date=TODAY))["closing_cash"]) == -500000   # cash is the same either way

    # counting it twice is refused, and a link can be undone (the latest one wins)
    assert (await client.post(f"/api/v1/assets/{a['id']}/record-purchase", headers=h)).status_code == 409
    assert (await link(b["id"], "0")).status_code == 200
    assert _by_code((await _balanced(client, h))["assets"])["1500"] == 300000
    inc = await _get(client, h, "accounts/income-statement", **ALL_TIME)
    assert {r["name"]: float(r["amount"]) for r in inc["expenses"]}["Equipment"] == 200000


async def test_linking_is_refused_for_things_that_are_not_asset_purchases(client):
    h = await _owner(client, "Refuse Farm", "fa-refuse@example.com")
    own = await _asset(client, h)                                                   # its own recorded purchase is already in
    other = await _asset(client, h, "Pump", "pump", cost="100", record=False)
    await client.post("/api/v1/finance/transactions", headers=h, json={"transaction_type": "income", "category": "milk_sale", "amount": "100", "transaction_date": TODAY})
    await client.post("/api/v1/finance/transactions", headers=h, json={"transaction_type": "expense", "category": "equipment", "amount": "100", "transaction_date": TODAY})
    rows = (await client.get("/api/v1/finance/transactions", headers=h)).json()
    income = next(r for r in rows if r["transaction_type"] == "income")["id"]
    expense = next(r for r in rows if r["transaction_type"] == "expense" and r["reference_type"] != "asset")["id"]
    own_purchase = next(r for r in rows if r["reference_type"] == "asset")["id"]
    post = lambda ft, asset: client.post("/api/v1/finance/fixed-assets/links", headers=h, json={"finance_transaction_id": ft, "asset_id": asset, "amount": "50"})
    assert (await post(income, other["id"])).status_code == 422          # income can't have paid for an asset
    assert (await post(own_purchase, other["id"])).status_code == 409    # already the asset's own purchase
    assert (await post(expense, own["id"])).status_code == 409           # that asset's cost is already in through its own purchase
    assert (await post(expense, other["id"])).status_code == 200


# ----------------------------------------------------------------- permissions and tenants
async def test_fixed_asset_endpoints_follow_the_finance_permissions_and_tenants(client):
    a = await _owner(client, "Iso Asset A", "fa-isoa@example.com")
    b = await _owner(client, "Iso Asset B", "fa-isob@example.com")
    asset = await _asset(client, a, record=False)
    await client.post("/api/v1/finance/transactions", headers=a, json={"transaction_type": "expense", "category": "equipment", "amount": "100", "transaction_date": TODAY})
    txn = (await client.get("/api/v1/finance/transactions", headers=a)).json()[0]["id"]
    body = {"finance_transaction_id": txn, "asset_id": asset["id"], "amount": "50"}
    assert (await client.post("/api/v1/finance/fixed-assets/links", headers=b, json=body)).status_code == 404     # not B's records
    assert (await _get(client, b, "fixed-assets", as_of=TODAY))["not_in_books"] == []
    assert await _get(client, b, "fixed-assets/expense-candidates") == []

    vet = await _staff(client, a, (await _roles(client, a))["Veterinarian"]["id"], "fa-vet@example.com")
    for path in ("fixed-assets", "fixed-assets/expense-candidates"):
        assert (await client.get(f"/api/v1/finance/{path}", headers=vet)).status_code == 403
    assert (await client.post("/api/v1/finance/fixed-assets/links", headers=vet, json=body)).status_code == 403
    assert (await client.post("/api/v1/finance/fixed-assets/links", headers=a, json=body)).status_code == 200


async def test_a_stock_expense_made_now_is_never_dated_after_the_servers_today(client):
    """Regression: between midnight and 03:00 Nairobi time the organisation's day is already tomorrow on the server's calendar,
    and the entry used to drop out of every 'up to today' report."""
    from tests.test_finance_accounting import _item, _move
    h = await _owner(client, "Clock Farm", "fa-clock@example.com")
    item = await _item(client, h)
    await _move(client, h, item, "purchase", 10, 10)
    await _move(client, h, item, "consumption", 5, 10)
    rows = (await client.get("/api/v1/finance/transactions", headers=h, params={"transaction_type": "expense"})).json()
    assert rows and all(r["transaction_date"] <= TODAY for r in rows)
    assert float((await _get(client, h, "summary", start_date="2000-01-01", end_date=TODAY))["total_expense"]) == 50
    bs = await _get(client, h, "accounts/balance-sheet", as_of=TODAY)
    assert _by_code(bs["assets"])["1200"] == 50                                  # purchases and use both count as of today
