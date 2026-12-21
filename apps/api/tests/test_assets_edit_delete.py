"""Assets: every detail can be edited and an asset can be deleted - with guards where the books, the shop or fuel logs depend on it."""
import pytest
from sqlalchemy import text

pytestmark = pytest.mark.asyncio


async def _register(client, org_name: str, email: str):
    reg = await client.post("/api/v1/auth/register", json={
        "organization_name": org_name, "full_name": "Owner", "email": email, "password": "supersecret123"})
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}


async def _asset(client, h, **over):
    body = {"name": "Massey Ferguson 375", "asset_type": "tractor", "serial_number": "MF-1", "acquisition_date": "2024-01-01",
            "acquisition_cost": "1500000", "useful_life_years": 10, "salvage_value": "150000", **over}
    r = await client.post("/api/v1/assets", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _audit(engine, like: str):
    async with engine.connect() as c:
        return (await c.execute(text("select action, entity_id, previous_value, new_value from audit_logs where action like :a"), {"a": like})).all()


# ------------------------------------------------------------------------------------------------------------- edit
async def test_every_detail_of_an_asset_can_be_edited(client, engine):
    h = await _register(client, "Edit Farm A", "ea1@example.com")
    a = await _asset(client, h)
    r = await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json={
        "asset_number": "TRC-7", "name": "Renamed", "asset_type": "pump", "serial_number": "S-99", "condition": "fair",
        "acquisition_date": "2023-05-01", "acquisition_cost": "900000", "useful_life_years": 8, "salvage_value": "1000",
        "warranty_expiry": "2030-01-01", "notes": "moved to the north farm"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["asset_number"], b["name"], b["asset_type"], b["serial_number"], b["condition"]) == ("TRC-7", "Renamed", "pump", "S-99", "fair")
    assert (b["acquisition_date"], float(b["acquisition_cost"]), b["useful_life_years"], float(b["salvage_value"])) == ("2023-05-01", 900000.0, 8, 1000.0)
    assert b["warranty_expiry"] == "2030-01-01" and b["notes"] == "moved to the north farm"
    assert b["category"] != a["category"] or b["asset_type"] == "pump"          # the category follows the type
    assert float(b["current_value"]) <= 900000.0                                 # depreciation is recomputed from the new inputs
    rows = await _audit(engine, "asset.update")
    assert len(rows) == 1 and rows[0][2]["name"] == "Massey Ferguson 375" and rows[0][3]["name"] == "Renamed"


async def test_optional_details_can_be_cleared_but_required_ones_cannot(client):
    h = await _register(client, "Edit Farm B", "eb1@example.com")
    a = await _asset(client, h)
    assert (await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json={"serial_number": None, "useful_life_years": None, "notes": None})).status_code == 200
    for field in ("name", "asset_type", "condition", "status", "asset_number"):
        r = await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json={field: None})
        assert r.status_code == 422, (field, r.text)
    assert (await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json={"asset_type": "not_a_type"})).status_code == 422
    assert (await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json={"acquisition_cost": "-5"})).status_code == 422


async def test_an_asset_number_must_stay_unique(client):
    h = await _register(client, "Edit Farm C", "ec1@example.com")
    first, second = await _asset(client, h), await _asset(client, h, name="Second")
    r = await client.patch(f"/api/v1/assets/{second['id']}", headers=h, json={"asset_number": first["asset_number"].lower()})
    assert r.status_code == 409 and "already has the number" in r.json()["detail"]
    assert (await client.patch(f"/api/v1/assets/{second['id']}", headers=h, json={"asset_number": second["asset_number"]})).status_code == 200   # its own number is fine


async def test_cost_and_date_lock_once_the_purchase_is_in_finance_but_everything_else_still_edits(client):
    h = await _register(client, "Edit Farm D", "ed1@example.com")
    a = await _asset(client, h)
    assert (await client.post(f"/api/v1/assets/{a['id']}/record-purchase", headers=h)).status_code == 200
    for body in ({"acquisition_cost": "1"}, {"acquisition_date": "2020-01-01"}):
        r = await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json=body)
        assert r.status_code == 409 and "already in Finance" in r.json()["detail"], r.text
    same = await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json={"acquisition_cost": "1500000", "name": "Still editable"})
    assert same.status_code == 200 and same.json()["name"] == "Still editable"       # re-sending the same cost is not a change
    assert (await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json={"useful_life_years": 12, "salvage_value": "5000"})).status_code == 200


async def test_a_disposed_assets_financial_details_are_frozen(client):
    h = await _register(client, "Edit Farm E", "ee1@example.com")
    a = await _asset(client, h)
    assert (await client.post(f"/api/v1/assets/{a['id']}/dispose", headers=h, json={"method": "scrapped"})).status_code == 200
    for body in ({"acquisition_cost": "5"}, {"acquisition_date": "2022-02-02"}, {"useful_life_years": 3}, {"salvage_value": "9"}):
        r = await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json=body)
        assert r.status_code == 409 and "disposed" in r.json()["detail"], r.text
    assert (await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json={"name": "Scrapped tractor", "notes": "sold for parts"})).status_code == 200


async def test_an_asset_cannot_point_at_another_organisations_supplier_or_farm(client):
    ha = await _register(client, "Edit Farm F", "ef1@example.com")
    hb = await _register(client, "Edit Farm G", "eg1@example.com")
    a = await _asset(client, ha)
    foreign_supplier = (await client.post("/api/v1/procurement/suppliers", headers=hb, json={"name": "Theirs"})).json()["id"]
    r = await client.patch(f"/api/v1/assets/{a['id']}", headers=ha, json={"supplier_id": foreign_supplier})
    assert r.status_code == 404
    mine = (await client.post("/api/v1/procurement/suppliers", headers=ha, json={"name": "Mine"})).json()["id"]
    assert (await client.patch(f"/api/v1/assets/{a['id']}", headers=ha, json={"supplier_id": mine})).json()["supplier_id"] == mine


# ----------------------------------------------------------------------------------------------------------- delete
async def test_an_unused_asset_can_be_deleted_along_with_its_maintenance_log(client, engine):
    h = await _register(client, "Del Farm A", "da1@example.com")
    a = await _asset(client, h)
    assert (await client.post(f"/api/v1/assets/{a['id']}/maintenance", headers=h, json={
        "maintenance_type": "service", "maintenance_date": "2025-01-01", "description": "Oil change", "cost": "4000"})).status_code == 201
    assert (await client.delete(f"/api/v1/assets/{a['id']}", headers=h)).status_code == 204
    assert (await client.get(f"/api/v1/assets/{a['id']}", headers=h)).status_code == 404
    assert (await client.get("/api/v1/assets", headers=h)).json() == []
    rows = await _audit(engine, "asset.delete")
    assert len(rows) == 1 and rows[0][2]["name"] == "Massey Ferguson 375" and rows[0][2]["maintenance_records"][0]["description"] == "Oil change"


async def test_an_asset_whose_purchase_is_in_finance_cannot_be_deleted(client):
    h = await _register(client, "Del Farm B", "db1@example.com")
    a = await _asset(client, h)
    await client.post(f"/api/v1/assets/{a['id']}/record-purchase", headers=h)
    r = await client.delete(f"/api/v1/assets/{a['id']}", headers=h)
    assert r.status_code == 409 and "Finance" in r.json()["detail"]
    assert (await client.get(f"/api/v1/assets/{a['id']}", headers=h)).status_code == 200


async def test_a_disposed_asset_stays_on_file(client):
    h = await _register(client, "Del Farm C", "dc1@example.com")
    a = await _asset(client, h)
    await client.post(f"/api/v1/assets/{a['id']}/dispose", headers=h, json={"method": "donated"})
    r = await client.delete(f"/api/v1/assets/{a['id']}", headers=h)
    assert r.status_code == 409 and "history" in r.json()["detail"]


async def test_an_asset_with_fuel_logs_cannot_be_deleted(client):
    h = await _register(client, "Del Farm D", "dd1@example.com")
    a = await _asset(client, h)
    fuel = await client.post("/api/v1/fuel", headers=h, json={"asset_id": a["id"], "log_date": "2026-01-02", "litres": 20, "cost": 0})
    assert fuel.status_code == 201, fuel.text
    r = await client.delete(f"/api/v1/assets/{a['id']}", headers=h)
    assert r.status_code == 409 and "fuel log" in r.json()["detail"]


async def test_deleting_is_scoped_to_your_own_organisation(client):
    ha = await _register(client, "Del Farm E", "de1@example.com")
    hb = await _register(client, "Del Farm F", "df1@example.com")
    a = await _asset(client, ha)
    assert (await client.delete(f"/api/v1/assets/{a['id']}", headers=hb)).status_code == 404
    assert (await client.patch(f"/api/v1/assets/{a['id']}", headers=hb, json={"name": "x"})).status_code == 404
    assert (await client.get(f"/api/v1/assets/{a['id']}", headers=ha)).status_code == 200
    assert (await client.delete(f"/api/v1/assets/{a['id']}")).status_code in (401, 403)


# ------------------------------------------------------------------------------------------------ maintenance log
async def test_a_maintenance_record_can_be_edited_and_deleted(client, engine):
    h = await _register(client, "Maint Farm A", "ma1@example.com")
    a = await _asset(client, h)
    rec = (await client.post(f"/api/v1/assets/{a['id']}/maintenance", headers=h, json={
        "maintenance_type": "service", "maintenance_date": "2025-01-01", "description": "Oil change", "cost": "4000"})).json()
    url = f"/api/v1/assets/{a['id']}/maintenance/{rec['id']}"
    r = await client.patch(url, headers=h, json={"maintenance_type": "repair", "maintenance_date": "2025-02-02", "description": "New filter",
                                                 "cost": "5500", "performed_by": "Joe", "next_due_date": "2025-08-02"})
    assert r.status_code == 200, r.text
    assert (r.json()["maintenance_type"], r.json()["description"], float(r.json()["cost"]), r.json()["performed_by"]) == ("repair", "New filter", 5500.0, "Joe")
    assert float((await client.get(f"/api/v1/assets/{a['id']}", headers=h)).json()["total_maintenance_cost"]) == 5500.0     # the roll-up follows
    for field in ("maintenance_type", "maintenance_date", "description"):
        assert (await client.patch(url, headers=h, json={field: None})).status_code == 422
    assert (await client.patch(url, headers=h, json={"cost": None})).status_code == 200
    assert (await client.delete(url, headers=h)).status_code == 204
    assert (await client.get(f"/api/v1/assets/{a['id']}/maintenance", headers=h)).json() == []
    assert len(await _audit(engine, "asset.maintenance.%")) == 3                  # two edits and the delete


async def test_a_maintenance_record_is_only_reachable_through_its_own_asset(client):
    h = await _register(client, "Maint Farm B", "mb1@example.com")
    one, two = await _asset(client, h), await _asset(client, h, name="Other")
    rec = (await client.post(f"/api/v1/assets/{one['id']}/maintenance", headers=h, json={
        "maintenance_type": "service", "maintenance_date": "2025-01-01", "description": "x"})).json()
    assert (await client.patch(f"/api/v1/assets/{two['id']}/maintenance/{rec['id']}", headers=h, json={"description": "y"})).status_code == 404
    assert (await client.delete(f"/api/v1/assets/{two['id']}/maintenance/{rec['id']}", headers=h)).status_code == 404
