"""Inventory categories and asset categories: the lists, the grouping, and the API behaviour around them."""
import pytest

from app.modules.assets import taxonomy as asset_tax
from app.modules.finance.models import TRANSACTION_CATEGORIES
from app.modules.inventory import taxonomy as inv_tax

pytestmark = pytest.mark.asyncio

# values that were valid before the categories were widened: they must never stop being valid
OLD_ITEM_CATEGORIES = {"feed", "medicine", "vaccine", "supply", "equipment", "consumable"}
OLD_ASSET_TYPES = {"tractor", "vehicle", "pump", "generator", "milking_equipment", "water_system", "building",
                   "fence", "tool", "machinery", "other"}


async def _register(client, org_name: str, email: str):
    reg = await client.post("/api/v1/auth/register", json={
        "organization_name": org_name, "full_name": "Owner", "email": email, "password": "supersecret123"})
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}


# ---- pure checks on the lists ------------------------------------------------------------------

def test_inventory_categories_keep_the_old_values_and_are_all_grouped():
    assert OLD_ITEM_CATEGORIES <= set(inv_tax.ITEM_CATEGORIES)
    assert len(set(inv_tax.ITEM_CATEGORIES)) == len(inv_tax.ITEM_CATEGORIES)
    assert set(inv_tax.CATEGORY_GROUPS.values()) <= set(inv_tax.INVENTORY_GROUPS)
    assert inv_tax.CATEGORY_LABELS["medicine"] == "Animal drugs"       # shown as animal drugs, stored as 'medicine'


def test_inventory_names_people_type_map_to_the_stored_value():
    n = inv_tax.normalize_category
    assert n("Animal drugs") == "medicine" and n("animal_drug") == "medicine" and n(" MEDICINE ") == "medicine"
    assert n("Vaccines") == "vaccine" and n("Fertiliser") == "fertilizer" and n("Diesel") == "fuel"
    assert n("Fuel & lubricants") == "fuel" and n("Feed additives & minerals") == "feed_additive"
    assert n("not a category") == "not a category" and n(None) is None


def test_every_item_cost_books_to_a_real_finance_category():
    assert set(inv_tax.FINANCE_CATEGORY_FOR_ITEM) <= set(inv_tax.ITEM_CATEGORIES)
    assert set(inv_tax.FINANCE_CATEGORY_FOR_ITEM.values()) <= set(TRANSACTION_CATEGORIES)
    # what was booked before is still booked the same way
    assert inv_tax.FINANCE_CATEGORY_FOR_ITEM["feed"] == "feed"
    assert inv_tax.FINANCE_CATEGORY_FOR_ITEM["medicine"] == inv_tax.FINANCE_CATEGORY_FOR_ITEM["vaccine"] == "veterinary"
    assert "supply" not in inv_tax.FINANCE_CATEGORY_FOR_ITEM and "equipment" not in inv_tax.FINANCE_CATEGORY_FOR_ITEM


def test_asset_types_keep_the_old_values_and_each_sits_in_exactly_one_category():
    assert OLD_ASSET_TYPES <= set(asset_tax.ASSET_TYPES)
    assert len(set(asset_tax.ASSET_TYPES)) == len(asset_tax.ASSET_TYPES)           # no type listed twice
    assert set(asset_tax.CATEGORY_OF_TYPE) == set(asset_tax.ASSET_TYPES)
    assert asset_tax.category_for("tractor") == "vehicles" and asset_tax.category_for("fence") == "land"
    assert asset_tax.category_for("cattle_crush") == "handling" and asset_tax.category_for("whatever") == "other_assets"
    assert all(len(t) <= 32 for t in asset_tax.ASSET_TYPES)                         # the column is String(32)


# ---- inventory API -----------------------------------------------------------------------------

async def test_new_inventory_categories_and_animal_drug_alias(client):
    h = await _register(client, "Category Farm A", "cat1@example.com")
    for name, category, stored in (("Mineral lick", "feed_additive", "feed_additive"), ("Diesel", "fuel", "fuel"),
                                   ("Hybrid maize seed", "seed", "seed"), ("Oxytet", "Animal drugs", "medicine"),
                                   ("Old style", "medicine", "medicine")):
        r = await client.post("/api/v1/inventory/items", headers=h, json={"name": name, "category": category, "unit": "kg"})
        assert r.status_code == 201, r.text
        assert r.json()["category"] == stored
    bad = await client.post("/api/v1/inventory/items", headers=h, json={"name": "X", "category": "livestock", "unit": "kg"})
    assert bad.status_code == 422


async def test_every_inventory_category_is_accepted_by_the_database(client):
    h = await _register(client, "Category Farm B", "cat2@example.com")
    for value in inv_tax.ITEM_CATEGORIES:
        r = await client.post("/api/v1/inventory/items", headers=h, json={"name": f"item {value}", "category": value, "unit": "kg"})
        assert r.status_code == 201, (value, r.text)


async def test_valuation_rows_carry_the_category(client):
    h = await _register(client, "Category Farm C", "cat3@example.com")
    item = (await client.post("/api/v1/inventory/items", headers=h, json={"name": "Dairy Meal", "category": "feed", "unit": "kg"})).json()
    await client.post(f"/api/v1/inventory/items/{item['id']}/movements", headers=h,
                      json={"movement_type": "purchase", "quantity": "100", "unit_cost": "40"})
    rows = (await client.get("/api/v1/inventory/valuation", headers=h)).json()
    assert rows[0]["category"] == "feed" and float(rows[0]["total_value"]) == 4000.0


# ---- assets API --------------------------------------------------------------------------------

async def test_every_asset_type_is_accepted_and_gets_its_category(client):
    h = await _register(client, "Category Farm D", "cat4@example.com")
    for value in asset_tax.ASSET_TYPES:
        r = await client.post("/api/v1/assets", headers=h, json={"name": f"asset {value}", "asset_type": value})
        assert r.status_code == 201, (value, r.text)
        assert r.json()["category"] == asset_tax.CATEGORY_OF_TYPE[value]
    assert (await client.post("/api/v1/assets", headers=h, json={"name": "X", "asset_type": "spaceship"})).status_code == 422


async def test_assets_can_be_filtered_by_category(client):
    h = await _register(client, "Category Farm E", "cat5@example.com")
    for name, asset_type in (("MF 375", "tractor"), ("Hilux", "pickup"), ("Borehole 1", "borehole"), ("Old pump", "pump")):
        await client.post("/api/v1/assets", headers=h, json={"name": name, "asset_type": asset_type})
    vehicles = (await client.get("/api/v1/assets", headers=h, params={"category": "vehicles"})).json()
    assert sorted(a["name"] for a in vehicles) == ["Hilux", "MF 375"]
    water = (await client.get("/api/v1/assets", headers=h, params={"category": "water"})).json()
    assert sorted(a["name"] for a in water) == ["Borehole 1", "Old pump"]
    assert len((await client.get("/api/v1/assets", headers=h)).json()) == 4            # no filter: everything, as before
    assert (await client.get("/api/v1/assets", headers=h, params={"category": "nonsense"})).json() == []
