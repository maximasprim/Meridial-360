"""Procurement: suppliers and purchase orders can be corrected and deleted - as far as the order's stage and the books allow."""
import pytest
from sqlalchemy import text

pytestmark = pytest.mark.asyncio


async def _register(client, org_name: str, email: str):
    reg = await client.post("/api/v1/auth/register", json={
        "organization_name": org_name, "full_name": "Owner", "email": email, "password": "supersecret123"})
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}


async def _supplier(client, h, name="Acme Supplies"):
    return (await client.post("/api/v1/procurement/suppliers", headers=h, json={"name": name})).json()["id"]


async def _item(client, h, name="Dairy Meal"):
    return (await client.post("/api/v1/inventory/items", headers=h, json={"name": name, "category": "feed", "unit": "kg"})).json()["id"]


async def _po(client, h, supplier_id=None, lines=None, **over):
    lines = lines or [{"description": "Transport", "quantity": "1", "unit_cost": "500", "expense_category": "transport"}]
    r = await client.post("/api/v1/procurement/purchase-orders", headers=h, json={"supplier_id": supplier_id or await _supplier(client, h), "items": lines, **over})
    assert r.status_code == 201, r.text
    return r.json()


async def _advance(client, h, po_id, *steps, **pay):
    for step in steps:
        r = await client.patch(f"/api/v1/procurement/purchase-orders/{po_id}/status", headers=h, json={"status": step, **(pay if step == "paid" else {})})
        assert r.status_code == 200, (step, r.text)


async def _audit(engine, like: str):
    async with engine.connect() as c:
        return (await c.execute(text("select action, previous_value, new_value from audit_logs where action like :a"), {"a": like})).all()


# ---------------------------------------------------------------------------------------------------------- suppliers
async def test_a_supplier_can_be_edited_but_not_left_nameless(client):
    h = await _register(client, "Proc Edit A", "pa1@example.com")
    sid = await _supplier(client, h)
    r = await client.patch(f"/api/v1/procurement/suppliers/{sid}", headers=h, json={
        "name": "Acme Ltd", "contact_person": "Jane", "phone": "0700", "email": "a@acme.co.ke", "address": "Nairobi", "tax_pin": "P0001",
        "products_supplied": "feed", "payment_terms": "30 days", "is_active": False, "notes": "slow to deliver"})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["is_active"], r.json()["payment_terms"]) == ("Acme Ltd", False, "30 days")
    for bad in ({"name": None}, {"name": ""}, {"is_active": None}):
        assert (await client.patch(f"/api/v1/procurement/suppliers/{sid}", headers=h, json=bad)).status_code == 422, bad


async def test_an_unused_supplier_can_be_deleted_but_a_used_one_cannot(client, engine):
    h = await _register(client, "Proc Del A", "pd1@example.com")
    unused = await _supplier(client, h, "Never used")
    assert (await client.delete(f"/api/v1/procurement/suppliers/{unused}", headers=h)).status_code == 204
    assert (await client.get(f"/api/v1/procurement/suppliers/{unused}", headers=h)).status_code == 404
    assert len(await _audit(engine, "procurement.supplier.delete")) == 1

    used = await _supplier(client, h, "Has an order")
    await _po(client, h, used)
    r = await client.delete(f"/api/v1/procurement/suppliers/{used}", headers=h)
    assert r.status_code == 409 and "inactive" in r.json()["detail"]

    with_asset = await _supplier(client, h, "Sold us a tractor")
    await client.post("/api/v1/assets", headers=h, json={"name": "Tractor", "asset_type": "tractor", "supplier_id": with_asset})
    r = await client.delete(f"/api/v1/procurement/suppliers/{with_asset}", headers=h)
    assert r.status_code == 409 and "asset" in r.json()["detail"]


async def test_suppliers_are_scoped_to_your_own_organisation(client):
    ha = await _register(client, "Proc Del B", "pdb1@example.com")
    hb = await _register(client, "Proc Del C", "pdc1@example.com")
    sid = await _supplier(client, ha)
    assert (await client.delete(f"/api/v1/procurement/suppliers/{sid}", headers=hb)).status_code == 404


# --------------------------------------------------------------------------------------------------- editing an order
async def test_a_requested_order_can_be_changed_in_every_detail(client, engine):
    h = await _register(client, "Proc Edit B", "pb1@example.com")
    first, second = await _supplier(client, h, "First"), await _supplier(client, h, "Second")
    meal, salt = await _item(client, h, "Meal"), await _item(client, h, "Salt")
    cycle = (await client.post("/api/v1/production-cycles", headers=h, json={"name": "Cycle A", "status": "running"})).json()["id"]
    po = await _po(client, h, first)
    r = await client.patch(f"/api/v1/procurement/purchase-orders/{po['id']}", headers=h, json={
        "po_number": "PO-CUSTOM-1", "supplier_id": second, "order_date": "2026-12-01", "expected_delivery_date": "2026-12-20", "notes": "urgent",
        "production_cycle_id": cycle,
        "items": [{"inventory_item_id": meal, "description": "Meal 50kg", "quantity": "10", "unit_cost": "45"},
                  {"inventory_item_id": salt, "description": "Salt", "quantity": "4", "unit_cost": "20.5"}]})
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["po_number"], b["supplier_id"], b["notes"], b["production_cycle_id"]) == ("PO-CUSTOM-1", second, "urgent", cycle)
    assert b["expected_delivery_date"] == "2026-12-20" and b["order_date"] == "2026-12-01"
    assert [i["description"] for i in b["items"]] == ["Meal 50kg", "Salt"] and float(b["total_amount"]) == 532.0     # 450 + 82
    assert b["status"] == "requested"                                                                                # editing never moves the status
    assert len((await client.get(f"/api/v1/procurement/purchase-orders/{po['id']}", headers=h)).json()["items"]) == 2
    rows = await _audit(engine, "procurement.po.update")
    assert len(rows) == 1 and len(rows[0][1]["items"]) == 1 and len(rows[0][2]["items"]) == 2


async def test_an_approved_or_ordered_order_can_still_be_edited_and_the_edit_is_audited(client, engine):
    h = await _register(client, "Proc Edit C", "pc1@example.com")
    po = await _po(client, h)
    await _advance(client, h, po["id"], "approved", "ordered")
    r = await client.patch(f"/api/v1/procurement/purchase-orders/{po['id']}", headers=h, json={
        "items": [{"description": "Transport (revised)", "quantity": "2", "unit_cost": "500", "expense_category": "transport"}]})
    assert r.status_code == 200 and r.json()["status"] == "ordered" and float(r.json()["total_amount"]) == 1000.0
    assert len(await _audit(engine, "procurement.po.update")) == 1


async def test_edit_guards_on_references_and_numbers(client):
    h = await _register(client, "Proc Edit D", "pd2@example.com")
    other = await _register(client, "Proc Edit E", "pe1@example.com")
    one, two = await _po(client, h), await _po(client, h)
    url = f"/api/v1/procurement/purchase-orders/{two['id']}"
    r = await client.patch(url, headers=h, json={"po_number": one["po_number"].lower()})
    assert r.status_code == 409 and "already has the number" in r.json()["detail"]
    assert (await client.patch(url, headers=h, json={"supplier_id": await _supplier(client, other)})).status_code == 404
    foreign_item = await _item(client, other)
    assert (await client.patch(url, headers=h, json={"items": [{"inventory_item_id": foreign_item, "description": "x", "quantity": "1", "unit_cost": "1"}]})).status_code == 404
    for bad in ({"items": []}, {"items": None}, {"supplier_id": None}, {"po_number": ""}, {"po_number": None}):
        assert (await client.patch(url, headers=h, json=bad)).status_code == 422, bad
    assert (await client.patch(url, headers=h, json={"payment_reference": "X"})).status_code == 409                  # not paid yet


async def test_once_goods_are_received_the_lines_supplier_and_number_are_locked_but_notes_and_dates_are_not(client):
    h = await _register(client, "Proc Edit F", "pf1@example.com")
    meal = await _item(client, h)
    po = await _po(client, h, lines=[{"inventory_item_id": meal, "description": "Meal", "quantity": "10", "unit_cost": "45"}])
    await _advance(client, h, po["id"], "approved", "ordered", "received")
    url = f"/api/v1/procurement/purchase-orders/{po['id']}"
    for body in ({"items": [{"description": "x", "quantity": "99", "unit_cost": "1"}]}, {"supplier_id": await _supplier(client, h, "Other")}, {"po_number": "PO-NEW"}):
        r = await client.patch(url, headers=h, json=body)
        assert r.status_code == 409 and "locked" in r.json()["detail"], r.text
    ok = await client.patch(url, headers=h, json={"notes": "received 2 days late", "expected_delivery_date": "2026-12-10", "order_date": "2026-12-01"})
    assert ok.status_code == 200 and ok.json()["notes"] == "received 2 days late"
    assert (await client.get(f"/api/v1/inventory/items/{meal}/movements", headers=h)).json()[0]["quantity"] == "10.00"   # the stock is untouched


async def test_payment_details_follow_the_payment_and_the_date_locks_once_it_is_in_finance(client):
    h = await _register(client, "Proc Edit G", "pg1@example.com")
    po = await _po(client, h)
    await _advance(client, h, po["id"], "approved", "ordered", "received", "invoiced", "paid", payment_method="bank", payment_reference="KCB-1", paid_on="2026-12-10")
    url = f"/api/v1/procurement/purchase-orders/{po['id']}"
    ok = await client.patch(url, headers=h, json={"payment_method": "mobile_money", "payment_reference": "QWE123"})
    assert ok.status_code == 200 and ok.json()["payment_reference"] == "QWE123" and ok.json()["payment_method"] == "mobile_money"
    locked = await client.patch(url, headers=h, json={"paid_on": "2026-12-11"})
    assert locked.status_code == 409 and "ledger" in locked.json()["detail"]
    cycle = (await client.post("/api/v1/production-cycles", headers=h, json={"name": "C", "status": "running"})).json()["id"]
    assert (await client.patch(url, headers=h, json={"production_cycle_id": cycle})).status_code == 409                # its expense is booked under no cycle


async def test_a_closed_cycles_orders_are_frozen(client):
    h = await _register(client, "Proc Edit H", "ph1@example.com")
    cycle = (await client.post("/api/v1/production-cycles", headers=h, json={"name": "Old cycle", "status": "running"})).json()["id"]
    po = await _po(client, h, production_cycle_id=cycle)
    assert (await client.post(f"/api/v1/production-cycles/{cycle}/close", headers=h, json={"force": True})).status_code == 200
    url = f"/api/v1/procurement/purchase-orders/{po['id']}"
    r = await client.patch(url, headers=h, json={"notes": "late change"})
    assert r.status_code == 409 and "closed" in r.json()["detail"]
    assert (await client.delete(url, headers=h)).status_code == 409


# ---------------------------------------------------------------------------------------------------- deleting an order
async def test_a_requested_order_can_be_deleted_and_disappears_everywhere(client, engine):
    h = await _register(client, "Proc Del D", "pd4@example.com")
    sid = await _supplier(client, h)
    po = await _po(client, h, sid)
    keep = await _po(client, h, sid)
    url = f"/api/v1/procurement/purchase-orders/{po['id']}"
    assert (await client.delete(url, headers=h, params={"reason": "ordered by mistake"})).status_code == 204
    assert (await client.get(url, headers=h)).status_code == 404
    assert [p["id"] for p in (await client.get("/api/v1/procurement/purchase-orders", headers=h)).json()] == [keep["id"]]
    assert (await client.patch(url, headers=h, json={"notes": "x"})).status_code == 404
    assert (await client.patch(f"{url}/status", headers=h, json={"status": "approved"})).status_code == 404
    assert (await client.delete(url, headers=h)).status_code == 404
    rows = await _audit(engine, "procurement.po.delete")
    assert len(rows) == 1 and rows[0][1]["po_number"] == po["po_number"] and rows[0][1]["items"][0]["description"] == "Transport" and rows[0][2]["reason"] == "ordered by mistake"
    async with engine.connect() as c:                                    # the order and its history stay on file; it is only voided
        row = (await c.execute(text("select voided_at is not null, (select count(*) from purchase_order_status_events e where e.purchase_order_id = p.id) from purchase_orders p where p.id = :i"), {"i": po["id"]})).one()
    assert tuple(row) == (True, 1)
    r = await client.delete(f"/api/v1/procurement/suppliers/{sid}", headers=h)
    assert r.status_code == 409                                          # the voided order still counts as history for its supplier


async def test_only_orders_that_never_reached_the_supplier_or_the_stock_room_can_be_deleted(client):
    h = await _register(client, "Proc Del E", "pe5@example.com")
    approved, received, rejected, cancelled = [await _po(client, h) for _ in range(4)]
    await _advance(client, h, approved["id"], "approved")
    await _advance(client, h, received["id"], "approved", "ordered", "received")
    await _advance(client, h, rejected["id"], "rejected")
    await _advance(client, h, cancelled["id"], "cancelled")
    base = "/api/v1/procurement/purchase-orders"
    r = await client.delete(f"{base}/{approved['id']}", headers=h)
    assert r.status_code == 409 and "Cancel it first" in r.json()["detail"]
    await _advance(client, h, approved["id"], "cancelled")
    assert (await client.delete(f"{base}/{approved['id']}", headers=h)).status_code == 204
    r = await client.delete(f"{base}/{received['id']}", headers=h)
    assert r.status_code == 409 and "cannot be deleted" in r.json()["detail"]
    assert (await client.delete(f"{base}/{rejected['id']}", headers=h)).status_code == 204
    assert (await client.delete(f"{base}/{cancelled['id']}", headers=h)).status_code == 204
    assert [p["id"] for p in (await client.get(base, headers=h)).json()] == [received["id"]]


async def test_a_deleted_order_does_not_count_in_a_production_cycles_summary(client):
    h = await _register(client, "Proc Del F", "pf6@example.com")
    cycle = (await client.post("/api/v1/production-cycles", headers=h, json={"name": "Counted", "status": "running"})).json()["id"]
    await _po(client, h, production_cycle_id=cycle)
    gone = await _po(client, h, production_cycle_id=cycle)
    count = lambda body: next(v for k, v in _flatten(body) if k.endswith("purchase_orders"))
    before = (await client.get(f"/api/v1/production-cycles/{cycle}/summary", headers=h)).json()
    assert (await client.delete(f"/api/v1/procurement/purchase-orders/{gone['id']}", headers=h)).status_code == 204
    after = (await client.get(f"/api/v1/production-cycles/{cycle}/summary", headers=h)).json()
    assert count(after) == count(before) - 1


def _flatten(obj, prefix=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _flatten(v, f"{prefix}.{k}" if prefix else k)
    else:
        yield prefix, obj


async def test_orders_are_scoped_to_your_own_organisation(client):
    ha = await _register(client, "Proc Del G", "pg7@example.com")
    hb = await _register(client, "Proc Del H", "ph7@example.com")
    po = await _po(client, ha)
    url = f"/api/v1/procurement/purchase-orders/{po['id']}"
    assert (await client.delete(url, headers=hb)).status_code == 404
    assert (await client.patch(url, headers=hb, json={"notes": "x"})).status_code == 404
    assert (await client.get(url, headers=ha)).status_code == 200
