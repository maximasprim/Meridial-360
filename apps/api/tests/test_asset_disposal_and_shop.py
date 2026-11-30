"""Disposing of an asset (and booking a sale to finance), and selling an asset through the public shop."""
import hashlib
import hmac
import json
from datetime import date, timedelta

import pytest

from app.core.config import get_settings

pytestmark = pytest.mark.asyncio
settings = get_settings()


async def _setup(client, org_name: str, email: str):
    reg = await client.post("/api/v1/auth/register", json={
        "organization_name": org_name, "full_name": "Owner", "email": email, "password": "supersecret123"})
    h = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    slug = (await client.get("/api/v1/auth/me", headers=h)).json()["organization"]["slug"]
    return h, slug


async def _asset(client, h, name="MF 275 Tractor", asset_type="tractor", **extra):
    body = {"name": name, "asset_type": asset_type, "acquisition_date": "2024-01-01", "acquisition_cost": "1000000",
            "useful_life_years": 10, "salvage_value": "100000", **extra}
    r = await client.post("/api/v1/assets", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _income(client, h, category):
    r = await client.get("/api/v1/finance/transactions", headers=h, params={"category": category, "limit": 100})
    assert r.status_code == 200, r.text
    return r.json()


# ---- disposal ----------------------------------------------------------------------------------

async def test_selling_an_asset_books_the_proceeds_as_income(client):
    h, _ = await _setup(client, "Dispose Farm A", "dispose1@example.com")
    a = await _asset(client, h)
    r = await client.post(f"/api/v1/assets/{a['id']}/dispose", headers=h,
                          json={"method": "sold", "proceeds": "750000", "notes": "Sold to a neighbour"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "disposed" and out["disposal_method"] == "sold" and out["disposed_on"] == date.today().isoformat()
    assert float(out["disposal_proceeds"]) == 750000
    assert out["disposal_book_value"] is not None
    assert float(out["disposal_gain_loss"]) == pytest.approx(750000 - float(out["disposal_book_value"]), abs=0.01)

    tx = await _income(client, h, "asset_sale")
    assert len(tx) == 1 and tx[0]["transaction_type"] == "income" and float(tx[0]["amount"]) == 750000
    assert tx[0]["reference_type"] == "asset" and tx[0]["reference_id"] == a["id"]


async def test_scrapping_an_asset_books_nothing(client):
    h, _ = await _setup(client, "Dispose Farm B", "dispose2@example.com")
    a = await _asset(client, h, name="Old pump", asset_type="pump")
    r = await client.post(f"/api/v1/assets/{a['id']}/dispose", headers=h, json={"method": "scrapped"})
    assert r.status_code == 200 and r.json()["status"] == "disposed" and r.json()["disposal_proceeds"] is None
    assert await _income(client, h, "asset_sale") == []


async def test_disposal_rules(client):
    h, _ = await _setup(client, "Dispose Farm C", "dispose3@example.com")
    a = await _asset(client, h)
    url = f"/api/v1/assets/{a['id']}/dispose"
    assert (await client.post(url, headers=h, json={"method": "sold"})).status_code == 422                       # a sale needs a price
    assert (await client.post(url, headers=h, json={"method": "scrapped", "proceeds": "500"})).status_code == 422  # only a sale has one
    assert (await client.post(url, headers=h, json={"method": "swapped"})).status_code == 422
    future = (date.today() + timedelta(days=3)).isoformat()
    assert (await client.post(url, headers=h, json={"method": "scrapped", "disposed_on": future})).status_code == 422
    assert (await client.post(url, headers=h, json={"method": "scrapped", "disposed_on": "2023-01-01"})).status_code == 422   # before it was bought
    assert (await client.post(url, headers=h, json={"method": "scrapped"})).status_code == 200
    assert (await client.post(url, headers=h, json={"method": "scrapped"})).status_code == 409                  # already disposed


async def test_disposal_takes_the_asset_off_the_shop(client):
    h, slug = await _setup(client, "Dispose Farm D", "dispose4@example.com")
    a = await _asset(client, h)
    await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json={"status": "for_sale"})
    listing = await client.post("/api/v1/listings", headers=h, json={
        "asset_id": a["id"], "title": "Tractor for sale", "pricing_type": "fixed", "price": "800000"})
    assert listing.status_code == 201, listing.text
    assert len((await client.get(f"/api/v1/public/{slug}/listings")).json()) == 1
    await client.post(f"/api/v1/assets/{a['id']}/dispose", headers=h, json={"method": "sold", "proceeds": "790000"})
    assert (await client.get(f"/api/v1/public/{slug}/listings")).json() == []


# ---- the shop ----------------------------------------------------------------------------------

async def test_an_asset_must_be_for_sale_to_be_listed(client):
    h, _ = await _setup(client, "Shop Farm A", "shop1@example.com")
    a = await _asset(client, h)
    r = await client.post("/api/v1/listings", headers=h, json={"asset_id": a["id"], "title": "Tractor", "pricing_type": "fixed", "price": "1"})
    assert r.status_code == 400
    both = await client.post("/api/v1/listings", headers=h, json={"asset_id": a["id"], "animal_id": a["id"], "title": "x"})
    assert both.status_code == 422                                                       # exactly one product


async def _listed_asset(client, h, price="800000"):
    a = await _asset(client, h)
    assert (await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json={"status": "for_sale"})).status_code == 200
    listing = await client.post("/api/v1/listings", headers=h, json={
        "asset_id": a["id"], "title": "MF 275 Tractor", "pricing_type": "fixed", "price": price})
    assert listing.status_code == 201, listing.text
    dup = await client.post("/api/v1/listings", headers=h, json={"asset_id": a["id"], "title": "Again", "pricing_type": "fixed", "price": price})
    assert dup.status_code == 409                                                        # one active listing per asset
    return a, listing.json()["slug"]


async def test_public_shop_shows_an_asset_without_its_internal_figures(client):
    h, slug = await _setup(client, "Shop Farm B", "shop2@example.com")
    a, listing_slug = await _listed_asset(client, h)
    rows = (await client.get(f"/api/v1/public/{slug}/listings")).json()
    assert len(rows) == 1 and rows[0]["listing_kind"] == "asset"
    assert rows[0]["asset_category"] == "vehicles" and rows[0]["asset_type"] == "tractor"
    detail = (await client.get(f"/api/v1/public/{slug}/listings/{listing_slug}")).json()
    assert detail["listing_kind"] == "asset" and float(detail["price"]) == 800000
    assert not {"acquisition_cost", "current_value", "serial_number", "asset_number", "disposal_book_value"} & set(detail)
    # filtering by species or crop never shows an asset
    assert (await client.get(f"/api/v1/public/{slug}/listings", params={"species": "cattle"})).json() == []


async def test_guest_order_reserves_the_asset_and_cancelling_releases_it(client):
    h, slug = await _setup(client, "Shop Farm C", "shop3@example.com")
    a, listing_slug = await _listed_asset(client, h)
    order = await client.post(f"/api/v1/public/{slug}/orders", json={
        "customer_name": "Jane Guest", "customer_email": "jane@shop3.example.com", "items": [{"listing_slug": listing_slug}]})
    assert order.status_code == 201, order.text
    assert (await client.get(f"/api/v1/assets/{a['id']}", headers=h)).json()["status"] == "reserved"
    assert (await client.get(f"/api/v1/public/{slug}/listings")).json() == []             # off the shop while held
    assert (await client.patch(f"/api/v1/assets/{a['id']}", headers=h, json={"status": "in_use"})).status_code == 409
    assert (await client.post(f"/api/v1/assets/{a['id']}/dispose", headers=h, json={"method": "scrapped"})).status_code == 409
    second = await client.post(f"/api/v1/public/{slug}/orders", json={
        "customer_name": "Bob", "customer_email": "bob@shop3.example.com", "items": [{"listing_slug": listing_slug}]})
    assert second.status_code == 404                                                      # listing is gone

    cancel = await client.post(f"/api/v1/orders/{order.json()['order_id']}/status", headers=h, json={"status": "cancelled"})
    assert cancel.status_code == 200, cancel.text
    assert (await client.get(f"/api/v1/assets/{a['id']}", headers=h)).json()["status"] == "for_sale"


async def test_paid_asset_order_disposes_the_asset_and_books_income_once(client):
    h, slug = await _setup(client, "Shop Farm D", "shop4@example.com")
    a, listing_slug = await _listed_asset(client, h, price="800000")
    email = "jane@shop4.example.com"
    order = await client.post(f"/api/v1/public/{slug}/orders", json={
        "customer_name": "Jane Guest", "customer_email": email, "items": [{"listing_slug": listing_slug}]})
    order_id = order.json()["order_id"]
    pay = await client.post(f"/api/v1/public/{slug}/orders/{order_id}/pay/mock", json={"phone_or_token": "x", "email": email})
    assert pay.status_code == 201, pay.text
    body = json.dumps({"provider_reference": pay.json()["provider_reference"], "event_id": "evt-asset-1", "status": "successful"}).encode()
    sig = hmac.new(settings.MOCK_PAYMENT_SECRET.encode(), body, hashlib.sha256).hexdigest()
    hook = await client.post("/api/v1/payments/webhooks/mock", content=body, headers={"x-mock-signature": sig})
    assert hook.status_code == 200, hook.text

    asset = (await client.get(f"/api/v1/assets/{a['id']}", headers=h)).json()
    assert asset["status"] == "disposed" and asset["disposal_method"] == "sold" and float(asset["disposal_proceeds"]) == 800000

    tx = await _income(client, h, "asset_sale")
    assert len(tx) == 1 and float(tx[0]["amount"]) == 800000 and tx[0]["reference_type"] == "order"   # booked by the payment, once
    assert await _income(client, h, "livestock_sale") == []
