"""Reversing a received or paid purchase order undoes Finance, stock and the books, and is refused once stock is used."""
import pytest

from tests.test_purchases_in_finance import PAY, _advance, _expenses, _po
from tests.test_roles_management import _owner

pytestmark = pytest.mark.asyncio
BASE = "/api/v1/procurement/purchase-orders"
STEPS = ("approved", "ordered", "received", "invoiced", "paid")


async def _setup(client, email):
    h = await _owner(client, "Reverse Farm", email)
    item = (await client.post("/api/v1/inventory/items", headers=h, json={"name": "Salt Lick", "category": "feed", "unit": "kg"})).json()["id"]
    return h, item


def _lines(item):
    return [{"inventory_item_id": item, "description": "Salt", "quantity": 10, "unit_cost": 90},
            {"description": "Delivery", "quantity": 1, "unit_cost": 500, "expense_category": "transport"}]


async def _stock(client, h, item):
    return next(float(i["current_stock"]) for i in (await client.get("/api/v1/inventory/items", headers=h)).json() if i["id"] == item)


async def test_reversing_a_paid_order_nets_everything_to_zero(client):
    h, item = await _setup(client, "rev1@example.com")
    po = await _po(client, h, _lines(item))
    await _advance(client, h, po["id"], *STEPS, **PAY)

    p = (await client.get(f"{BASE}/{po['id']}/reversal-preview", headers=h)).json()
    assert p["can_reverse"] and len(p["finance"]) == 1 and len(p["stock"]) == 1 and float(p["stock_payment"]) == 900
    assert await _stock(client, h, item) == 10                                  # a preview changes nothing

    r = await client.post(f"{BASE}/{po['id']}/reverse?reason=wrong price", headers=h)
    assert r.status_code == 200, r.text
    assert await _stock(client, h, item) == 0
    assert sum(float(t["amount"]) for t in await _expenses(client, h)) == 0
    assert (await client.get(BASE, headers=h)).json() == []
    assert (await client.post(f"{BASE}/{po['id']}/reverse?reason=again", headers=h)).status_code == 404

    value = (await client.get("/api/v1/inventory/valuation", headers=h)).json()
    assert all(float(row["total_value"]) == 0 for row in value)


async def test_the_wrong_price_does_not_linger_in_stock_costing(client):
    h, item = await _setup(client, "rev2@example.com")
    good = await _po(client, h, [{"inventory_item_id": item, "description": "Salt", "quantity": 5, "unit_cost": 100}])
    await _advance(client, h, good["id"], "approved", "ordered", "received")
    bad = (await client.post(BASE, headers=h, json={"supplier_id": good["supplier_id"], "items": [
        {"inventory_item_id": item, "description": "Salt", "quantity": 5, "unit_cost": 9999}]})).json()
    await _advance(client, h, bad["id"], "approved", "ordered", "received")
    assert (await client.post(f"{BASE}/{bad['id']}/reverse?reason=typo", headers=h)).status_code == 200
    row = (await client.get("/api/v1/inventory/valuation", headers=h)).json()[0]
    assert float(row["total_value"]) == 500 and float(row["quantity_on_hand"]) == 5


async def test_used_stock_blocks_the_reversal_and_nothing_changes(client):
    h, item = await _setup(client, "rev3@example.com")
    po = await _po(client, h, _lines(item))
    await _advance(client, h, po["id"], *STEPS, **PAY)
    used = await client.post(f"/api/v1/inventory/items/{item}/movements", headers=h, json={"movement_type": "consumption", "quantity": 2})
    assert used.status_code == 201, used.text
    r = await client.post(f"{BASE}/{po['id']}/reverse?reason=wrong", headers=h)
    assert r.status_code == 409 and "Salt Lick" in r.json()["detail"]
    assert await _stock(client, h, item) == 8 and len((await client.get(BASE, headers=h)).json()) == 1


async def test_an_unreceived_order_is_left_to_delete(client):
    h, item = await _setup(client, "rev4@example.com")
    po = await _po(client, h, _lines(item))
    assert (await client.post(f"{BASE}/{po['id']}/reverse?reason=nope", headers=h)).status_code == 409


async def test_the_books_end_where_they_started(client):
    h, item = await _setup(client, "rev5@example.com")
    po = await _po(client, h, _lines(item))
    await _advance(client, h, po["id"], *STEPS, **PAY)
    assert (await client.post(f"{BASE}/{po['id']}/reverse?reason=wrong supplier", headers=h)).status_code == 200
    r = await client.get("/api/v1/finance/accounts/trial-balance", headers=h)
    assert r.status_code == 200, r.text
    tb = r.json()
    assert tb["balanced"] and all(float(row["balance"]) == 0 for row in tb["rows"]), tb["rows"]


async def test_only_the_farm_owner_can_reverse(client, engine):
    from sqlalchemy import text

    h, item = await _setup(client, "rev6@example.com")
    po = await _po(client, h, _lines(item))
    await _advance(client, h, po["id"], *STEPS, **PAY)
    async with engine.begin() as c:     # same permissions, but no longer the Farm Owner
        await c.execute(text("UPDATE roles SET name = 'Manager Copy' WHERE name = 'Farm Owner'"))
    assert (await client.get(f"{BASE}/{po['id']}/reversal-preview", headers=h)).status_code == 403
    assert (await client.post(f"{BASE}/{po['id']}/reverse?reason=nope", headers=h)).status_code == 403
