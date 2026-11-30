"""Remove or correct a weight from an animal's weights table (void + append: weight_records stays append-only)."""
from datetime import timedelta

import pytest

from tests.test_roles_management import _owner
from tests.test_weights_report import TODAY, _animal, _farm, _weigh

pytestmark = pytest.mark.asyncio


async def _detail(client, h, animal):
    r = await client.get(f"/api/v1/weights/animals/{animal}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _row(detail, days_ago):
    day = (TODAY - timedelta(days=days_ago)).isoformat()
    return next(p for p in detail["series"] if p["date"] == day)


async def _setup(client, email):
    h = await _owner(client, "Edit Weights Farm", email)
    farm = await _farm(client, h)
    a = await _animal(client, h, farm, "E-001")
    for d, kg in ((30, 300), (20, 320), (10, 300), (0, 340)):     # the weight 10 days ago is a test weight
        await _weigh(client, h, a, TODAY - timedelta(days=d), kg)
    return h, a


async def test_removing_a_test_weight_takes_it_out_of_the_history(client, engine):
    h, a = await _setup(client, "weights-void@example.com")
    detail = await _detail(client, h, a)
    assert all(p["record_id"] for p in detail["series"])
    rid = _row(detail, 10)["record_id"]

    r = await client.post(f"/api/v1/weights/animals/{a}/records/{rid}/void", headers=h, json={"reason": "test weight"})
    assert r.status_code == 200, r.text
    detail = await _detail(client, h, a)
    assert [p["weight_kg"] for p in detail["series"]] == [300, 320, 340]
    assert detail["animal"]["weigh_count"] == 3

    again = await client.post(f"/api/v1/weights/animals/{a}/records/{rid}/void", headers=h, json={})
    assert again.status_code == 409


async def test_removing_the_latest_weight_resets_the_current_weight(client, engine):
    h, a = await _setup(client, "weights-void-latest@example.com")
    rid = _row(await _detail(client, h, a), 0)["record_id"]
    r = await client.post(f"/api/v1/weights/animals/{a}/records/{rid}/void", headers=h, json={})
    assert r.status_code == 200 and r.json()["current_weight"] == 300
    assert (await _detail(client, h, a))["animal"]["current_kg"] == 300


async def test_correcting_a_weight_and_its_date(client, engine):
    h, a = await _setup(client, "weights-correct@example.com")
    rid = _row(await _detail(client, h, a), 10)["record_id"]

    r = await client.put(f"/api/v1/weights/animals/{a}/records/{rid}", headers=h, json={"weight_kg": 330})
    assert r.status_code == 200, r.text
    detail = await _detail(client, h, a)
    assert [p["weight_kg"] for p in detail["series"]] == [300, 320, 330, 340]
    new_id = _row(detail, 10)["record_id"]
    assert new_id and new_id != rid                      # the old record was set aside, a new one added

    moved = await client.put(f"/api/v1/weights/animals/{a}/records/{new_id}", headers=h,
                             json={"weight_kg": 330, "recorded_on": (TODAY - timedelta(days=5)).isoformat()})
    assert moved.status_code == 200, moved.text
    detail = await _detail(client, h, a)
    assert [p["date"] for p in detail["series"]][-2] == (TODAY - timedelta(days=5)).isoformat()


async def test_correction_rules(client, engine):
    h, a = await _setup(client, "weights-rules@example.com")
    rid = _row(await _detail(client, h, a), 10)["record_id"]
    url = f"/api/v1/weights/animals/{a}/records/{rid}"
    assert (await client.put(url, headers=h, json={"weight_kg": 0})).status_code == 422
    assert (await client.put(url, headers=h, json={"weight_kg": 300})).status_code == 400          # nothing changed
    future = (TODAY + timedelta(days=2)).isoformat()
    assert (await client.put(url, headers=h, json={"weight_kg": 310, "recorded_on": future})).status_code == 422


async def test_another_organisation_cannot_touch_the_weight(client, engine):
    h, a = await _setup(client, "weights-owner@example.com")
    rid = _row(await _detail(client, h, a), 10)["record_id"]
    other = await _owner(client, "Other Farm", "weights-other@example.com")
    assert (await client.post(f"/api/v1/weights/animals/{a}/records/{rid}/void", headers=other, json={})).status_code == 404
    assert (await client.put(f"/api/v1/weights/animals/{a}/records/{rid}", headers=other, json={"weight_kg": 310})).status_code == 404
