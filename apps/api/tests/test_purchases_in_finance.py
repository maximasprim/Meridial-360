"""Paying for what was procured: non-stock lines reach Finance when the order is paid; stock keeps reaching it when used;
an asset's purchase is booked only when asked, and only once."""
from datetime import date, timedelta

import pytest

from tests.test_roles_management import _owner

pytestmark = pytest.mark.asyncio


async def _supplier(client, h):
    return (await client.post("/api/v1/procurement/suppliers", headers=h, json={"name": "Acme Supplies"})).json()["id"]


async def _po(client, h, lines):
    r = await client.post("/api/v1/procurement/purchase-orders", headers=h, json={"supplier_id": await _supplier(client, h), "items": lines})
    assert r.status_code == 201, r.text
    return r.json()


async def _advance(client, h, po_id, *steps, **pay):
    for step in steps:
        body = {"status": step, **(pay if step == "paid" else {})}
        r = await client.patch(f"/api/v1/procurement/purchase-orders/{po_id}/status", headers=h, json=body)
        assert r.status_code == 200, (step, r.text)
    return r.json()


async def _expenses(client, h, **params):
    return (await client.get("/api/v1/finance/transactions", headers=h, params={"transaction_type": "expense", **params})).json()


PAY = {"payment_method": "bank", "payment_reference": "KCB-12345"}


async def test_non_stock_lines_are_booked_when_the_order_is_paid(client):
    h = await _owner(client, "Buy Farm A", "buy1@example.com")
    item = (await client.post("/api/v1/inventory/items", headers=h, json={"name": "Dairy Meal", "category": "feed", "unit": "kg"})).json()["id"]
    po = await _po(client, h, [
        {"inventory_item_id": item, "description": "Dairy meal", "quantity": "10", "unit_cost": "45"},                       # stock: not booked now
        {"description": "Tractor repair", "quantity": "1", "unit_cost": "12000", "expense_category": "maintenance"},
        {"description": "Delivery", "quantity": "2", "unit_cost": "1500", "expense_category": "transport"},
        {"description": "Spare hose", "quantity": "1", "unit_cost": "500"},                                                  # no category: other expense
    ])
    assert float(po["total_amount"]) == 450 + 12000 + 3000 + 500 and float(po["finance_amount"]) == 15500 and po["finance_recorded"] is False
    paid = await _advance(client, h, po["id"], "approved", "ordered", "received", "invoiced", "paid", paid_on=date.today().isoformat(), **PAY)
    assert paid["payment_method"] == "bank" and paid["payment_reference"] == "KCB-12345" and paid["finance_recorded"] is True
    rows = {r["category"]: r for r in await _expenses(client, h)}
    assert set(rows) == {"maintenance", "transport", "other_expense"}                          # nothing for the feed: it is booked when used
    assert float(rows["maintenance"]["amount"]) == 12000 and float(rows["transport"]["amount"]) == 3000 and float(rows["other_expense"]["amount"]) == 500
    assert rows["maintenance"]["reference_type"] == "purchase_order" and rows["maintenance"]["reference_id"] == po["id"]
    assert po["po_number"] in rows["maintenance"]["description"]


async def test_stock_still_reaches_finance_when_it_is_used_and_is_not_counted_twice(client):
    h = await _owner(client, "Buy Farm B", "buy2@example.com")
    item = (await client.post("/api/v1/inventory/items", headers=h, json={"name": "Dairy Meal", "category": "feed", "unit": "kg"})).json()["id"]
    po = await _po(client, h, [{"inventory_item_id": item, "description": "Dairy meal", "quantity": "100", "unit_cost": "40"}])
    await _advance(client, h, po["id"], "approved", "ordered", "received", "invoiced", "paid", **PAY)
    assert await _expenses(client, h) == []                                                     # paying booked nothing: it is all stock
    used = await client.post(f"/api/v1/inventory/items/{item}/movements", headers=h, json={"movement_type": "consumption", "quantity": "25"})
    assert used.status_code == 201, used.text
    feed = await _expenses(client, h, category="feed")
    assert len(feed) == 1 and float(feed[0]["amount"]) == 25 * 40                              # booked once, when used


async def test_marking_paid_needs_payment_details(client):
    h = await _owner(client, "Buy Farm C", "buy3@example.com")
    po = await _po(client, h, [{"description": "Repair", "quantity": "1", "unit_cost": "100", "expense_category": "maintenance"}])
    await _advance(client, h, po["id"], "approved", "ordered", "received", "invoiced")
    url = f"/api/v1/procurement/purchase-orders/{po['id']}/status"
    assert (await client.patch(url, headers=h, json={"status": "paid"})).status_code == 422                                   # no method
    assert (await client.patch(url, headers=h, json={"status": "paid", "payment_method": "barter"})).status_code == 422
    future = (date.today() + timedelta(days=3)).isoformat()
    assert (await client.patch(url, headers=h, json={"status": "paid", "payment_method": "cash", "paid_on": future})).status_code == 422
    assert await _expenses(client, h) == []                                                     # nothing booked by the failed attempts
    assert (await client.patch(url, headers=h, json={"status": "paid", "payment_method": "cash"})).status_code == 200
    assert (await client.patch(url, headers=h, json={"status": "paid", "payment_method": "cash"})).status_code == 400          # not twice
    assert len(await _expenses(client, h)) == 1


async def test_a_stock_line_takes_no_category(client):
    h = await _owner(client, "Buy Farm D", "buy4@example.com")
    item = (await client.post("/api/v1/inventory/items", headers=h, json={"name": "Salt", "category": "feed_additive", "unit": "kg"})).json()["id"]
    bad = await client.post("/api/v1/procurement/purchase-orders", headers=h, json={"supplier_id": await _supplier(client, h), "items": [
        {"inventory_item_id": item, "description": "Salt", "quantity": "1", "unit_cost": "1", "expense_category": "feed"}]})
    assert bad.status_code == 422
    worse = await client.post("/api/v1/procurement/purchase-orders", headers=h, json={"supplier_id": await _supplier(client, h), "items": [
        {"description": "Thing", "quantity": "1", "unit_cost": "1", "expense_category": "livestock_sale"}]})
    assert worse.status_code == 422                                                              # an income category is not allowed


async def test_record_in_finance_catches_up_an_order_and_never_doubles_it(client):
    h = await _owner(client, "Buy Farm E", "buy5@example.com")
    stock_only = await _po(client, h, [{"description": "Service", "quantity": "1", "unit_cost": "800", "expense_category": "veterinary"}])
    url = f"/api/v1/procurement/purchase-orders/{stock_only['id']}/record-in-finance"
    assert (await client.post(url, headers=h)).status_code == 409                               # not paid yet
    await _advance(client, h, stock_only["id"], "approved", "ordered", "received", "invoiced", "paid", **PAY)
    assert (await client.post(url, headers=h)).status_code == 409                               # already recorded when it was paid
    assert len(await _expenses(client, h)) == 1

    item = (await client.post("/api/v1/inventory/items", headers=h, json={"name": "Feed", "category": "feed", "unit": "kg"})).json()["id"]
    only_stock = await _po(client, h, [{"inventory_item_id": item, "description": "Feed", "quantity": "1", "unit_cost": "10"}])
    await _advance(client, h, only_stock["id"], "approved", "ordered", "received", "invoiced", "paid", **PAY)
    nothing = await client.post(f"/api/v1/procurement/purchase-orders/{only_stock['id']}/record-in-finance", headers=h)
    assert nothing.status_code == 422 and "stock" in nothing.json()["detail"]
    assert len(await _expenses(client, h)) == 1


async def test_purchase_orders_are_private_to_the_organisation(client):
    h = await _owner(client, "Buy Farm F", "buy6@example.com")
    po = await _po(client, h, [{"description": "Repair", "quantity": "1", "unit_cost": "100", "expense_category": "maintenance"}])
    other = await _owner(client, "Buy Farm G", "buy7@example.com")
    assert (await client.post(f"/api/v1/procurement/purchase-orders/{po['id']}/record-in-finance", headers=other)).status_code == 404


# ---- assets --------------------------------------------------------------------------------------------------------

async def test_an_asset_purchase_is_booked_only_when_asked(client):
    h = await _owner(client, "Buy Farm H", "buy8@example.com")
    quiet = await client.post("/api/v1/assets", headers=h, json={"name": "Old pump", "asset_type": "pump", "acquisition_cost": "50000", "acquisition_date": "2025-06-01"})
    assert quiet.status_code == 201 and quiet.json()["purchase_recorded_at"] is None
    assert await _expenses(client, h, category="equipment") == []                              # unticked: Finance untouched

    ticked = await client.post("/api/v1/assets", headers=h, json={"name": "New tractor", "asset_type": "tractor", "acquisition_cost": "2400000",
                                                                  "acquisition_date": "2026-03-10", "record_in_finance": True})
    assert ticked.status_code == 201, ticked.text
    assert ticked.json()["purchase_recorded_at"] and float(ticked.json()["purchase_recorded_amount"]) == 2400000
    rows = await _expenses(client, h, category="equipment")
    assert len(rows) == 1 and float(rows[0]["amount"]) == 2400000 and rows[0]["transaction_date"] == "2026-03-10"
    assert rows[0]["reference_type"] == "asset" and rows[0]["reference_id"] == ticked.json()["id"]


async def test_ticking_the_box_needs_a_cost(client):
    h = await _owner(client, "Buy Farm I", "buy9@example.com")
    r = await client.post("/api/v1/assets", headers=h, json={"name": "Free gift", "asset_type": "tool", "record_in_finance": True})
    assert r.status_code == 422
    assert (await client.get("/api/v1/assets", headers=h)).json() == []                          # nothing half-created


async def test_record_purchase_later_from_the_asset_and_only_once(client):
    h = await _owner(client, "Buy Farm J", "buy10@example.com")
    asset = (await client.post("/api/v1/assets", headers=h, json={"name": "Generator", "asset_type": "generator", "acquisition_cost": "180000", "acquisition_date": "2026-01-15"})).json()
    url = f"/api/v1/assets/{asset['id']}/record-purchase"
    done = await client.post(url, headers=h)
    assert done.status_code == 200 and done.json()["purchase_recorded_at"]
    assert (await client.post(url, headers=h)).status_code == 409                                # never twice
    assert len(await _expenses(client, h, category="equipment")) == 1
    free = (await client.post("/api/v1/assets", headers=h, json={"name": "Donated bench", "asset_type": "tool"})).json()
    assert (await client.post(f"/api/v1/assets/{free['id']}/record-purchase", headers=h)).status_code == 422     # no cost to record
    other = await _owner(client, "Buy Farm K", "buy11@example.com")
    assert (await client.post(url, headers=other)).status_code == 404
