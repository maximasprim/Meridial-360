"""Cash on hand, bank and mobile money as separate accounts: how each payment is placed, transfers, loans, assigning payments
that did not say, and the new ledger categories."""
from datetime import date, timedelta
from uuid import uuid4

import pytest

from tests.test_roles_management import _owner, _roles, _staff

pytestmark = pytest.mark.asyncio
TODAY = date.today().isoformat()
D0 = (date.today() - timedelta(days=5)).isoformat()
WINDOW = {"start_date": D0, "end_date": TODAY}


async def _get(client, h, path, **params):
    r = await client.get(f"/api/v1/finance/{path}", headers=h, params=params)
    assert r.status_code == 200, (path, r.text)
    return r.json()


async def _fund(client, h, kind, amount, account=None, to=None, on=D0, note=None):
    body = {"entry_type": kind, "amount": str(amount), "entry_date": on, **({"payment_account": account} if account else {}),
            **({"to_account": to} if to else {}), **({"note": note} if note else {})}
    r = await client.post("/api/v1/finance/equity-entries", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _txn(client, h, kind, category, amount, account=None, **extra):
    body = {"transaction_type": kind, "category": category, "amount": str(amount), "transaction_date": TODAY,
            **({"payment_account": account} if account else {}), **extra}
    r = await client.post("/api/v1/finance/transactions", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _balances(summary):
    return {a["code"]: float(a["balance"]) for a in summary["accounts"]}


async def test_each_payment_is_placed_by_how_it_was_made(client):
    h = await _owner(client, "Split Farm", "cash-split@example.com")
    # opening money in each account
    await _fund(client, h, "opening_balance", 10000, "cash")
    await _fund(client, h, "opening_balance", 50000, "bank")
    await _fund(client, h, "opening_balance", 2000, "mobile_money")

    # customer payments: the method on the payment decides the account
    cust = (await client.post("/api/v1/customers", json={"name": "Kamau", "phone": "0712345678"}, headers=h)).json()["id"]
    await client.post("/api/v1/receivables/charges", headers=h, json={"customer_id": cust, "amount": 9000, "entry_date": TODAY, "description": "Sale"})
    for method, amount in (("mpesa", 3000), ("bank", 2000), ("cheque", 500), ("cash", 1000)):
        r = await client.post("/api/v1/receivables/payments", headers=h, json={"customer_id": cust, "amount": amount, "entry_date": TODAY, "method": method})
        assert r.status_code == 201, r.text

    # a manual expense that says its account, and one that does not
    await _txn(client, h, "expense", "feed", 700, "bank")
    await _txn(client, h, "expense", "labour", 300)

    # a purchase order paid by mobile money: stock lines and non-stock lines both follow the order's payment method
    item = (await client.post("/api/v1/inventory/items", headers=h, json={"name": "Meal", "category": "feed", "unit": "kg"})).json()["id"]
    sup = (await client.post("/api/v1/procurement/suppliers", headers=h, json={"name": "Acme"})).json()["id"]
    po = (await client.post("/api/v1/procurement/purchase-orders", headers=h, json={"supplier_id": sup, "items": [
        {"inventory_item_id": item, "description": "Meal", "quantity": "10", "unit_cost": "20"},
        {"description": "Delivery", "quantity": "1", "unit_cost": "100", "expense_category": "transport"}]})).json()
    for step in ("approved", "ordered", "received", "invoiced"):
        await client.patch(f"/api/v1/procurement/purchase-orders/{po['id']}/status", headers=h, json={"status": step})
    r = await client.patch(f"/api/v1/procurement/purchase-orders/{po['id']}/status", headers=h,
                           json={"status": "paid", "paid_on": TODAY, "payment_method": "mobile_money", "payment_reference": "MP-1"})
    assert r.status_code == 200, r.text

    summary = await _get(client, h, "cash-accounts", as_of=TODAY)
    bal = _balances(summary)
    assert bal["1000"] == 10000 + 1000                       # opening + the customer who paid cash
    assert bal["1010"] == 50000 + 2000 + 500 - 700           # opening + bank + cheque (banked) - the bank expense
    assert bal["1020"] == 2000 + 3000 - 200 - 100            # opening + M-Pesa - the PO's stock and non-stock lines
    assert bal["1090"] == -300                               # the expense that did not say
    assert summary["unclassified"]["count"] == 1 and float(summary["unclassified"]["net"]) == -300
    assert float(summary["total"]) == sum(bal.values())

    # every statement still agrees
    bs = await _get(client, h, "accounts/balance-sheet", as_of=TODAY)
    assert bs["balanced"] is True and float(bs["total_cash_and_bank"]) == float(summary["total"])
    assert (await _get(client, h, "accounts/trial-balance", as_of=TODAY))["balanced"] is True
    flow = await _get(client, h, "cash-flow", **WINDOW)
    assert float(flow["closing_cash"]) == float(summary["total"])
    per = {a["code"]: float(a["closing"]) for a in flow["accounts"]}
    assert per == bal                                        # the cash-flow report ends at each account's balance


async def test_a_transfer_moves_money_between_accounts_and_never_changes_profit(client):
    h = await _owner(client, "Transfer Farm", "cash-transfer@example.com")
    await _fund(client, h, "opening_balance", 10000, "cash")
    before = await _get(client, h, "accounts/income-statement", **WINDOW)
    await _fund(client, h, "transfer", 3000, "cash", "bank", note="deposit")           # cash banked
    await _fund(client, h, "transfer", 500, "bank", "mobile_money", note="top up M-Pesa")
    bal = _balances(await _get(client, h, "cash-accounts", as_of=TODAY))
    assert bal["1000"] == 7000 and bal["1010"] == 2500 and bal["1020"] == 500
    after = await _get(client, h, "accounts/income-statement", **WINDOW)
    assert before["net_profit"] == after["net_profit"]
    flow = await _get(client, h, "cash-flow", **WINDOW)
    assert float(flow["total_cash_in"]) == 0 and float(flow["total_cash_out"]) == 0        # nothing entered or left the business
    by = {a["code"]: a for a in flow["accounts"]}
    assert float(by["1000"]["transfers_out"]) == 3000 and float(by["1010"]["transfers_in"]) == 3000
    assert float(by["1010"]["transfers_out"]) == 500 and float(by["1020"]["transfers_in"]) == 500
    assert (await _get(client, h, "accounts/balance-sheet", as_of=TODAY))["balanced"] is True

    post = lambda body: client.post("/api/v1/finance/equity-entries", headers=h, json={"entry_date": D0, "amount": "10", **body})
    assert (await post({"entry_type": "transfer", "payment_account": "cash", "to_account": "cash"})).status_code == 422     # same account
    assert (await post({"entry_type": "transfer", "payment_account": "cash"})).status_code == 422                          # no destination
    assert (await post({"entry_type": "drawing", "payment_account": "cash", "to_account": "bank"})).status_code == 422     # only transfers
    assert (await post({"entry_type": "loan_received"})).status_code == 422                                                # which account?
    assert (await post({"entry_type": "transfer", "payment_account": "cheque", "to_account": "bank"})).status_code == 422


async def test_loans_are_a_liability_and_only_interest_is_an_expense(client):
    h = await _owner(client, "Loan Farm", "cash-loan@example.com")
    await _fund(client, h, "loan_received", 100000, "bank", note="Bank loan")
    await _fund(client, h, "loan_repayment", 20000, "bank", note="Instalment (principal)")
    await _txn(client, h, "expense", "interest_expense", 500, "bank")                        # the interest part is an ordinary expense

    bs = await _get(client, h, "accounts/balance-sheet", as_of=TODAY)
    assert bs["balanced"] is True
    liabilities = {a["code"]: float(a["amount"]) for a in bs["liabilities"]}
    assert liabilities["2100"] == 80000
    assert {a["code"]: float(a["amount"]) for a in bs["assets"]}["1010"] == 100000 - 20000 - 500
    inc = await _get(client, h, "accounts/income-statement", **WINDOW)
    assert float(inc["net_profit"]) == -500                                                   # principal is not an expense
    assert [e["name"] for e in inc["expenses"]] == ["Interest expense"]
    flow = await _get(client, h, "cash-flow", **WINDOW)
    assert {r["label"]: float(r["amount"]) for r in flow["owner_in"]} == {"Loans received": 100000.0}
    assert {r["label"]: float(r["amount"]) for r in flow["owner_out"]} == {"Loan repayments (principal)": 20000.0}
    assert {r["label"]: float(r["amount"]) for r in flow["cash_out"]} == {"Interest expense": 500.0}


async def test_payments_with_no_account_can_be_assigned_and_reassigned(client):
    h = await _owner(client, "Assign Farm", "cash-assign@example.com")
    a = await _txn(client, h, "income", "livestock_sale", 5000)
    b = await _txn(client, h, "expense", "feed", 1200)
    classified = await _txn(client, h, "expense", "transport", 400, "cash")           # said its account at the time

    waiting = await _get(client, h, "cash-accounts/unclassified", as_of=TODAY)
    ids = {i["source_id"]: float(i["amount"]) for i in waiting["items"]}
    assert waiting["total"] == 2 and ids == {a["id"]: 5000.0, b["id"]: -1200.0} and float(waiting["net"]) == 3800
    assert classified["id"] not in ids

    r = await client.post("/api/v1/finance/cash-accounts/assign", headers=h, json={"source_ids": [a["id"], b["id"]], "payment_account": "bank"})
    assert r.status_code == 200 and r.json()["assigned"] == 2
    bal = _balances(await _get(client, h, "cash-accounts", as_of=TODAY))
    assert bal["1010"] == 3800 and bal["1000"] == -400 and "1090" not in bal             # nothing waiting: the account is not shown
    assert (await _get(client, h, "cash-accounts/unclassified", as_of=TODAY))["total"] == 0

    # saying it again records nothing; a different choice replaces it (the latest wins) - the ledger itself is never edited
    again = await client.post("/api/v1/finance/cash-accounts/assign", headers=h, json={"source_ids": [a["id"]], "payment_account": "bank"})
    assert again.json()["assigned"] == 0 and again.json()["already_there"] == 1
    await client.post("/api/v1/finance/cash-accounts/assign", headers=h, json={"source_ids": [a["id"]], "payment_account": "mobile_money"})
    bal = _balances(await _get(client, h, "cash-accounts", as_of=TODAY))
    assert bal["1020"] == 5000 and bal["1010"] == -1200
    assert (await _get(client, h, "accounts/balance-sheet", as_of=TODAY))["balanced"] is True

    # only real payments, never anything else
    nonsense = await client.post("/api/v1/finance/cash-accounts/assign", headers=h, json={"source_ids": [str(uuid4())], "payment_account": "bank"})
    assert nonsense.status_code == 422
    assert (await client.post("/api/v1/finance/cash-accounts/assign", headers=h, json={"source_ids": [a["id"]], "payment_account": "cheque"})).status_code == 422
    assert (await client.post("/api/v1/finance/cash-accounts/assign", headers=h, json={"source_ids": []})).status_code == 422


async def test_legacy_funding_entries_without_an_account_can_be_assigned(client):
    h = await _owner(client, "Legacy Fund Farm", "cash-legacy@example.com")
    entry = await _fund(client, h, "opening_balance", 8000)                              # entered before accounts were separate
    assert _balances(await _get(client, h, "cash-accounts", as_of=TODAY)) == {"1000": 0.0, "1010": 0.0, "1020": 0.0, "1090": 8000.0}
    r = await client.post("/api/v1/finance/cash-accounts/assign", headers=h, json={"source_ids": [entry["id"]], "payment_account": "bank"})
    assert r.json()["assigned"] == 1
    assert _balances(await _get(client, h, "cash-accounts", as_of=TODAY))["1010"] == 8000
    # one that named its account is final: it cannot be reassigned, only offset by a transfer
    fixed = await _fund(client, h, "opening_balance", 100, "cash")
    assert (await client.post("/api/v1/finance/cash-accounts/assign", headers=h, json={"source_ids": [fixed["id"]], "payment_account": "bank"})).status_code == 422


async def test_assignments_are_tenant_isolated_and_permissioned(client):
    a = await _owner(client, "Iso Cash A", "cash-isoa@example.com")
    b = await _owner(client, "Iso Cash B", "cash-isob@example.com")
    txn = await _txn(client, a, "income", "livestock_sale", 900)
    assert (await client.post("/api/v1/finance/cash-accounts/assign", headers=b, json={"source_ids": [txn["id"]], "payment_account": "bank"})).status_code == 422
    assert (await _get(client, b, "cash-accounts/unclassified", as_of=TODAY))["total"] == 0

    vet = await _staff(client, a, (await _roles(client, a))["Veterinarian"]["id"], "cash-vet@example.com")
    for path in ("cash-accounts", "cash-accounts/unclassified"):
        assert (await client.get(f"/api/v1/finance/{path}", headers=vet)).status_code == 403
    assert (await client.post("/api/v1/finance/cash-accounts/assign", headers=vet, json={"source_ids": [txn["id"]], "payment_account": "bank"})).status_code == 403


async def test_a_transaction_that_names_its_account_is_classified_immediately(client):
    h = await _owner(client, "Named Farm", "cash-named@example.com")
    await _txn(client, h, "income", "milk_sale", 2500, "mobile_money")
    bal = _balances(await _get(client, h, "cash-accounts", as_of=TODAY))
    assert bal["1020"] == 2500 and "1090" not in bal
    assert (await client.post("/api/v1/finance/transactions", headers=h, json={
        "transaction_type": "income", "category": "milk_sale", "amount": "1", "transaction_date": TODAY, "payment_account": "cheque"})).status_code == 422


NEW_INCOME = ("manure_sale", "hides_skins_sale", "breeding_service", "grants_subsidies", "rental_income", "interest_income")
NEW_EXPENSE = ("bank_charges", "mobile_money_charges", "interest_expense", "taxes_licenses", "professional_fees", "communication",
               "packaging", "breeding_costs")


async def test_every_new_category_is_accepted_and_has_its_own_account(client):
    h = await _owner(client, "Category Farm", "cash-cats@example.com")
    for c in NEW_INCOME:
        await _txn(client, h, "income", c, 100, "cash")
    for c in NEW_EXPENSE:
        await _txn(client, h, "expense", c, 10, "cash")
    inc = await _get(client, h, "accounts/income-statement", **WINDOW)
    assert len(inc["revenue"]) == len(NEW_INCOME) and len(inc["expenses"]) == len(NEW_EXPENSE)
    names = {r["name"] for r in inc["revenue"] + inc["expenses"]}
    assert not names & {"Other revenue", "Other expenses"}              # none of them falls into "other"
    assert float(inc["net_profit"]) == 100 * len(NEW_INCOME) - 10 * len(NEW_EXPENSE)
    # the management view sees them too, by category, and unknown categories are still refused
    summary = await _get(client, h, "summary", **WINDOW)
    assert set(summary["income_by_category"]) == set(NEW_INCOME) and set(summary["expense_by_category"]) == set(NEW_EXPENSE)
    bad = await client.post("/api/v1/finance/transactions", headers=h, json={"transaction_type": "expense", "category": "made_up", "amount": "1", "transaction_date": TODAY})
    assert bad.status_code == 422


async def test_the_database_itself_enforces_the_new_rules(client, engine):
    """The API checks are not the only guard: the table constraints hold even for a direct write."""
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    h = await _owner(client, "DB Farm", "cash-db@example.com")
    await _txn(client, h, "expense", "bank_charges", 5, "bank")          # a new category is allowed by the constraint
    async with engine.begin() as conn:
        org = (await conn.execute(text("select organization_id from finance_transactions limit 1"))).scalar_one()
    for sql in (
        "insert into finance_equity_entries (id, organization_id, entry_type, amount, entry_date) values (gen_random_uuid(), :o, 'transfer', 5, current_date)",
        "insert into finance_equity_entries (id, organization_id, entry_type, amount, entry_date, payment_account, to_account) values (gen_random_uuid(), :o, 'transfer', 5, current_date, 'cash', 'cash')",
        "insert into finance_equity_entries (id, organization_id, entry_type, amount, entry_date) values (gen_random_uuid(), :o, 'loan_received', 5, current_date)",
        "insert into cash_account_assignments (id, organization_id, source_id, payment_account) values (gen_random_uuid(), :o, gen_random_uuid(), 'wallet')",
    ):
        with pytest.raises(IntegrityError):
            async with engine.begin() as conn:
                await conn.execute(text(sql), {"o": org})
    # and an assignment can never be edited or deleted (append-only)
    async with engine.begin() as conn:
        await conn.execute(text("insert into cash_account_assignments (id, organization_id, source_id, payment_account) values (gen_random_uuid(), :o, gen_random_uuid(), 'bank')"), {"o": org})
    for sql in ("update cash_account_assignments set payment_account = 'cash'", "delete from cash_account_assignments"):
        with pytest.raises(Exception):
            async with engine.begin() as conn:
                await conn.execute(text(sql))
