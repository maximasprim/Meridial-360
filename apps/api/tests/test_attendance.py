"""Attendance: daily roster, recording, clock in/out, leave on the roster, monthly summary."""
from datetime import date, timedelta

import pytest

from tests.test_roles_management import _owner

pytestmark = pytest.mark.asyncio


async def _two(client, name, email):
    h = await _owner(client, name, email)
    a = (await client.post("/api/v1/employees", headers=h, json={"full_name": "Alice Worker", "hire_date": "2020-01-01"})).json()
    b = (await client.post("/api/v1/employees", headers=h, json={"full_name": "Bob Worker", "hire_date": "2020-01-01"})).json()
    return h, a, b


async def test_record_a_day_with_hours(client):
    h, a, b = await _two(client, "Attend Farm A", "attend1@example.com")
    r = await client.put(f"/api/v1/attendance/{a['id']}/2026-02-10", headers=h, json={"status": "present", "clock_in": "08:00:00", "clock_out": "17:30:00"})
    assert r.status_code == 200, r.text
    assert float(r.json()["hours_worked"]) == 9.5
    again = await client.put(f"/api/v1/attendance/{a['id']}/2026-02-10", headers=h, json={"status": "late", "clock_in": "09:00:00"})
    assert again.status_code == 200 and again.json()["status"] == "late" and again.json()["id"] == r.json()["id"]      # updates, never duplicates
    roster = (await client.get("/api/v1/attendance/roster?date=2026-02-10", headers=h)).json()
    rows = {x["employee_name"]: x for x in roster["rows"]}
    assert rows["Alice Worker"]["record"]["status"] == "late" and rows["Bob Worker"]["record"] is None and roster["is_rest_day"] is False


async def test_validation(client):
    h, a, b = await _two(client, "Attend Farm B", "attend2@example.com")
    url = f"/api/v1/attendance/{a['id']}"
    assert (await client.put(f"{url}/{(date.today() + timedelta(days=5)).isoformat()}", headers=h, json={"status": "present"})).status_code == 422
    assert (await client.put(f"{url}/2026-02-10", headers=h, json={"status": "present", "clock_in": "17:00:00", "clock_out": "08:00:00"})).status_code == 422
    assert (await client.put(f"{url}/2026-02-10", headers=h, json={"status": "absent", "clock_in": "08:00:00"})).status_code == 422
    assert (await client.put(f"{url}/2026-02-10", headers=h, json={"status": "sleeping"})).status_code == 422
    assert (await client.put(f"{url}/2019-12-31", headers=h, json={"status": "present"})).status_code == 422             # before they were hired
    other = await _owner(client, "Attend Farm C", "attend3@example.com")
    assert (await client.put(f"{url}/2026-02-10", headers=other, json={"status": "present"})).status_code == 404


async def test_bulk_record_is_all_or_nothing(client):
    h, a, b = await _two(client, "Attend Farm D", "attend4@example.com")
    ok = await client.post("/api/v1/attendance/bulk", headers=h, json={"work_date": "2026-02-11", "rows": [{"employee_id": a["id"], "status": "present"}, {"employee_id": b["id"], "status": "absent"}]})
    assert ok.status_code == 200 and [x["status"] for x in ok.json()] == ["present", "absent"]
    bad = await client.post("/api/v1/attendance/bulk", headers=h, json={"work_date": "2026-02-12", "rows": [
        {"employee_id": a["id"], "status": "present"}, {"employee_id": b["id"], "status": "present", "clock_in": "10:00:00", "clock_out": "09:00:00"}]})
    assert bad.status_code == 422
    roster = (await client.get("/api/v1/attendance/roster?date=2026-02-12", headers=h)).json()
    assert all(r["record"] is None for r in roster["rows"])                                                              # the good row was not saved either


async def test_clock_in_and_out(client):
    h, a, b = await _two(client, "Attend Farm E", "attend5@example.com")
    first = await client.post(f"/api/v1/attendance/{a['id']}/clock-in", headers=h)
    assert first.status_code == 200 and first.json()["clock_in"] is not None and first.json()["status"] in ("present", "late")
    assert (await client.post(f"/api/v1/attendance/{a['id']}/clock-in", headers=h)).status_code == 409                   # already in
    assert (await client.post(f"/api/v1/attendance/{b['id']}/clock-out", headers=h)).status_code == 409                  # never clocked in


async def test_leave_shows_on_the_roster_and_the_summary_counts(client):
    h, a, b = await _two(client, "Attend Farm F", "attend6@example.com")
    types = {t["name"]: t for t in (await client.get("/api/v1/leave/types", headers=h)).json()}
    await client.post("/api/v1/leave/requests", headers=h, json={"employee_id": b["id"], "leave_type_id": types["Annual leave"]["id"], "start_date": "2026-02-10", "end_date": "2026-02-11", "approve_now": True})
    roster = (await client.get("/api/v1/attendance/roster?date=2026-02-10", headers=h)).json()
    assert {r["employee_name"]: r["on_leave"] for r in roster["rows"]} == {"Alice Worker": None, "Bob Worker": "Annual leave"}
    for day, status in (("2026-02-02", "present"), ("2026-02-03", "present"), ("2026-02-04", "late"), ("2026-02-05", "half_day"), ("2026-02-06", "absent")):
        await client.put(f"/api/v1/attendance/{a['id']}/{day}", headers=h, json={"status": status})
    rows = {r["employee_name"]: r for r in (await client.get("/api/v1/attendance/summary?start=2026-02-01&end=2026-02-28", headers=h)).json()}
    alice, bob = rows["Alice Worker"], rows["Bob Worker"]
    assert (float(alice["present"]), float(alice["late"]), float(alice["half_day"]), float(alice["absent"])) == (2, 1, 1, 1)
    assert float(bob["leave_days"]) == 2
    assert (await client.get("/api/v1/attendance/summary?start=2026-02-01&end=2028-02-28", headers=h)).status_code == 400
