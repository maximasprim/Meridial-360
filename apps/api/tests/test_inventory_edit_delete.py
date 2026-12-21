"""Inventory items: every detail can be edited, and an item can be deleted - but the permanent stock ledger sets the limits."""
import pytest
from sqlalchemy import text

pytestmark = pytest.mark.asyncio


async def _register(client, org_name: str, email: str):
    reg = await client.post("/api/v1/auth/register", json={
        "organization_name": org_name, "full_name": "Owner", "email": email, "password": "supersecret123"})
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}


async def _item(client, h, **over):
    r = await client.post("/api/v1/inventory/items", headers=h, json={"name": "Dairy Meal", "category": "feed", "unit": "kg", "reorder_level": "20", **over})
    assert r.status_code == 201, r.text
    return r.json()


async def _move(client, h, item_id, movement_type, quantity, **over):
    r = await client.post(f"/api/v1/inventory/items/{item_id}/movements", headers=h, json={"movement_type": movement_type, "quantity": str(quantity), **over})
    return r


async def _audit(engine, like: str):
    async with engine.connect() as c:
        return (await c.execute(text("select action, previous_value, new_value from audit_logs where action like :a"), {"a": like})).all()


# ------------------------------------------------------------------------------------------------------------- edit
async def test_every_detail_of_a_stock_item_can_be_edited(client, engine):
    h = await _register(client, "Inv Edit A", "ia1@example.com")
    it = await _item(client, h)
    farm = (await client.post("/api/v1/farms", headers=h, json={"name": "North Farm"})).json()["id"]
    r = await client.patch(f"/api/v1/inventory/items/{it['id']}", headers=h, json={
        "name": "Dairy Meal 16%", "category": "supply", "unit": "bag", "reorder_level": "35.5", "allow_negative_stock": True,
        "notes": "buy from the co-op", "farm_id": farm})
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["name"], b["category"], b["unit"], float(b["reorder_level"]), b["allow_negative_stock"], b["notes"], b["farm_id"]) == \
           ("Dairy Meal 16%", "supply", "bag", 35.5, True, "buy from the co-op", farm)
    assert b["current_stock"] == "0"  or float(b["current_stock"]) == 0.0
    assert [i["name"] for i in (await client.get("/api/v1/inventory/items", headers=h)).json()] == ["Dairy Meal 16%"]
    assert len(await _audit(engine, "inventory.item.update")) == 1


async def test_a_label_like_animal_drugs_is_understood_when_editing_the_category(client):
    h = await _register(client, "Inv Edit B", "ib1@example.com")
    it = await _item(client, h, category="supply")
    r = await client.patch(f"/api/v1/inventory/items/{it['id']}", headers=h, json={"category": "Animal drugs"})
    assert r.status_code == 200 and r.json()["category"] == "medicine"


async def test_required_details_cannot_be_cleared_or_made_invalid(client):
    h = await _register(client, "Inv Edit C", "ic1@example.com")
    it = await _item(client, h)
    url = f"/api/v1/inventory/items/{it['id']}"
    for field in ("name", "category", "unit", "reorder_level", "allow_negative_stock"):
        assert (await client.patch(url, headers=h, json={field: None})).status_code == 422, field
    assert (await client.patch(url, headers=h, json={"reorder_level": "-1"})).status_code == 422
    assert (await client.patch(url, headers=h, json={"category": "not_a_category"})).status_code == 422
    assert (await client.patch(url, headers=h, json={"notes": None})).status_code == 200


async def test_the_unit_is_locked_once_there_is_stock_history(client):
    h = await _register(client, "Inv Edit D", "id1@example.com")
    it = await _item(client, h)
    url = f"/api/v1/inventory/items/{it['id']}"
    assert (await client.patch(url, headers=h, json={"unit": "bag"})).status_code == 200            # nothing recorded yet: free to change
    assert (await _move(client, h, it["id"], "purchase", 10, unit_cost="40")).status_code == 201
    r = await client.patch(url, headers=h, json={"unit": "kg"})
    assert r.status_code == 409 and "stock movement" in r.json()["detail"]
    assert (await client.patch(url, headers=h, json={"unit": "bag", "name": "Renamed"})).status_code == 200   # same unit again is not a change


async def test_the_category_cannot_move_to_a_different_finance_category_once_usage_was_booked(client):
    h = await _register(client, "Inv Edit E", "ie1@example.com")
    it = await _item(client, h)
    url = f"/api/v1/inventory/items/{it['id']}"
    await _move(client, h, it["id"], "purchase", 10, unit_cost="40")
    # a purchase alone books nothing to Finance, so the category is still free
    assert (await client.patch(url, headers=h, json={"category": "supply"})).status_code == 200
    assert (await client.patch(url, headers=h, json={"category": "feed"})).status_code == 200
    assert (await _move(client, h, it["id"], "consumption", 2, unit_cost="40")).status_code == 201   # now 80 is in the ledger as a feed expense
    r = await client.patch(url, headers=h, json={"category": "medicine"})
    assert r.status_code == 409 and "Finance" in r.json()["detail"]
    assert (await client.patch(url, headers=h, json={"category": "feed_additive"})).status_code == 200  # books the same way (feed)


async def test_negative_stock_cannot_be_switched_off_while_the_balance_is_below_zero(client):
    h = await _register(client, "Inv Edit F", "if1@example.com")
    it = await _item(client, h, allow_negative_stock=True)
    url = f"/api/v1/inventory/items/{it['id']}"
    assert (await _move(client, h, it["id"], "consumption", 5)).status_code == 201                   # balance -5
    r = await client.patch(url, headers=h, json={"allow_negative_stock": False})
    assert r.status_code == 409 and "below zero" in r.json()["detail"]
    assert (await _move(client, h, it["id"], "adjustment", 5)).status_code == 201                    # back to 0
    assert (await client.patch(url, headers=h, json={"allow_negative_stock": False})).status_code == 200


async def test_a_stock_item_cannot_be_moved_to_another_organisations_farm(client):
    ha = await _register(client, "Inv Edit G", "ig1@example.com")
    hb = await _register(client, "Inv Edit H", "ih1@example.com")
    it = await _item(client, ha)
    foreign = (await client.post("/api/v1/farms", headers=hb, json={"name": "Theirs"})).json()["id"]
    assert (await client.patch(f"/api/v1/inventory/items/{it['id']}", headers=ha, json={"farm_id": foreign})).status_code == 404


# ----------------------------------------------------------------------------------------------------------- delete
async def test_an_item_with_no_history_can_be_deleted(client, engine):
    h = await _register(client, "Inv Del A", "xa1@example.com")
    it = await _item(client, h)
    assert (await client.delete(f"/api/v1/inventory/items/{it['id']}", headers=h)).status_code == 204
    assert (await client.get("/api/v1/inventory/items", headers=h)).json() == []
    rows = await _audit(engine, "inventory.item.delete")
    assert len(rows) == 1 and rows[0][1]["name"] == "Dairy Meal"
    assert (await client.delete(f"/api/v1/inventory/items/{it['id']}", headers=h)).status_code == 404


async def test_an_item_with_any_stock_movement_cannot_be_deleted(client):
    h = await _register(client, "Inv Del B", "xb1@example.com")
    it = await _item(client, h)
    await _move(client, h, it["id"], "opening_balance", 5)
    r = await client.delete(f"/api/v1/inventory/items/{it['id']}", headers=h)
    assert r.status_code == 409 and "permanent" in r.json()["detail"]
    assert len((await client.get("/api/v1/inventory/items", headers=h)).json()) == 1


async def test_an_item_on_a_purchase_order_cannot_be_deleted_until_the_order_is_gone(client):
    h = await _register(client, "Inv Del C", "xc1@example.com")
    it = await _item(client, h)
    sup = (await client.post("/api/v1/procurement/suppliers", headers=h, json={"name": "Acme"})).json()["id"]
    po = (await client.post("/api/v1/procurement/purchase-orders", headers=h, json={
        "supplier_id": sup, "items": [{"inventory_item_id": it["id"], "description": "meal", "quantity": "2", "unit_cost": "10"}]})).json()
    r = await client.delete(f"/api/v1/inventory/items/{it['id']}", headers=h)
    assert r.status_code == 409 and "purchase order" in r.json()["detail"]
    assert (await client.delete(f"/api/v1/procurement/purchase-orders/{po['id']}", headers=h)).status_code == 204
    assert (await client.delete(f"/api/v1/inventory/items/{it['id']}", headers=h)).status_code == 204


async def test_items_are_scoped_to_your_own_organisation(client):
    ha = await _register(client, "Inv Del D", "xd1@example.com")
    hb = await _register(client, "Inv Del E", "xe1@example.com")
    it = await _item(client, ha)
    assert (await client.delete(f"/api/v1/inventory/items/{it['id']}", headers=hb)).status_code == 404
    assert (await client.patch(f"/api/v1/inventory/items/{it['id']}", headers=hb, json={"name": "x"})).status_code == 404
    assert len((await client.get("/api/v1/inventory/items", headers=ha)).json()) == 1
