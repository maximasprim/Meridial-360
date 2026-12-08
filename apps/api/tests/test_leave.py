"""Leave: types, requests and approval, balances (with part-year entitlement), public holidays."""
import pytest

from tests.test_roles_management import _owner

pytestmark = pytest.mark.asyncio


async def _setup(client, name, email, **employee):
    h = await _owner(client, name, email)
    emp = (await client.post("/api/v1/employees", headers=h, json={"full_name": "Leave Person", "hire_date": "2020-01-01", **employee})).json()
    types = {t["name"]: t for t in (await client.get("/api/v1/leave/types", headers=h)).json()}
    return h, emp, types


async def _balance(client, h, emp, year, type_name):
    rows = (await client.get(f"/api/v1/leave/balances?year={year}&employee_id={emp['id']}", headers=h)).json()
    return next((l for l in rows[0]["lines"] if l["leave_type_name"] == type_name), None)


async def test_default_types_are_created_for_a_new_organisation(client):
    h, emp, types = await _setup(client, "Leave Farm A", "leave1@example.com")
    assert {"Annual leave", "Sick leave", "Maternity leave", "Paternity leave", "Unpaid leave"} <= set(types)
    assert float(types["Annual leave"]["days_per_year"]) == 21 and types["Unpaid leave"]["days_per_year"] is None
    assert types["Unpaid leave"]["is_paid"] is False and types["Maternity leave"]["applies_to"] == "female"


async def test_a_request_counts_working_days_and_approval_uses_the_balance(client):
    h, emp, types = await _setup(client, "Leave Farm B", "leave2@example.com")
    body = {"employee_id": emp["id"], "leave_type_id": types["Annual leave"]["id"], "start_date": "2026-03-02", "end_date": "2026-03-06"}
    r = await client.post("/api/v1/leave/requests", headers=h, json=body)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "pending" and float(r.json()["days"]) == 5 and r.json()["employee_name"] == "Leave Person"
    line = await _balance(client, h, emp, 2026, "Annual leave")
    assert (float(line["entitlement"]), float(line["taken"]), float(line["pending"]), float(line["remaining"])) == (21, 0, 5, 21)

    ok = await client.post(f"/api/v1/leave/requests/{r.json()['id']}/approve", headers=h, json={"note": "Enjoy"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved" and ok.json()["review_note"] == "Enjoy"
    line = await _balance(client, h, emp, 2026, "Annual leave")
    assert (float(line["taken"]), float(line["pending"]), float(line["remaining"])) == (5, 0, 16)
    assert (await client.post(f"/api/v1/leave/requests/{r.json()['id']}/approve", headers=h, json={})).status_code == 409   # already decided


async def test_request_rules(client):
    h, emp, types = await _setup(client, "Leave Farm C", "leave3@example.com", gender="male")
    annual, maternity = types["Annual leave"]["id"], types["Maternity leave"]["id"]
    ask = lambda **kw: client.post("/api/v1/leave/requests", headers=h, json={"employee_id": emp["id"], "leave_type_id": annual, **kw})
    assert (await ask(start_date="2026-03-08", end_date="2026-03-08")).status_code == 422          # a Sunday: no working day
    assert (await ask(start_date="2026-03-10", end_date="2026-03-09")).status_code == 422          # ends before it starts
    assert (await ask(start_date="2026-03-02", end_date="2026-05-30")).status_code == 422          # more than the 21 days he has
    assert (await client.post("/api/v1/leave/requests", headers=h, json={
        "employee_id": emp["id"], "leave_type_id": maternity, "start_date": "2026-03-02", "end_date": "2026-03-06"})).status_code == 422   # not offered to a man
    first = await ask(start_date="2026-03-02", end_date="2026-03-06")
    assert first.status_code == 201
    assert (await ask(start_date="2026-03-04", end_date="2026-03-10")).status_code == 409          # overlaps the first
    half = await ask(start_date="2026-03-09", end_date="2026-03-09", days="0.5")
    assert half.status_code == 201 and float(half.json()["days"]) == 0.5
    assert (await ask(start_date="2026-03-10", end_date="2026-03-10", days="1.3")).status_code == 422


async def test_public_holidays_are_not_counted(client):
    h, emp, types = await _setup(client, "Leave Farm D", "leave4@example.com")
    fixed = await client.post("/api/v1/leave/holidays/kenya-fixed?year=2026", headers=h)
    assert fixed.status_code == 200 and len(fixed.json()) == 7
    assert len((await client.post("/api/v1/leave/holidays/kenya-fixed?year=2026", headers=h)).json()) == 7        # running it again adds nothing
    r = await client.post("/api/v1/leave/requests", headers=h, json={
        "employee_id": emp["id"], "leave_type_id": types["Annual leave"]["id"], "start_date": "2026-04-29", "end_date": "2026-05-02"})
    assert float(r.json()["days"]) == 3                      # Wed, Thu, (Fri is Labour Day), Sat
    dup = await client.post("/api/v1/leave/holidays", headers=h, json={"holiday_date": "2026-05-01", "name": "Again"})
    assert dup.status_code == 409


async def test_adjustments_and_part_year_entitlement(client):
    h, emp, types = await _setup(client, "Leave Farm E", "leave5@example.com")
    annual = types["Annual leave"]["id"]
    adj = await client.post("/api/v1/leave/adjustments", headers=h, json={"employee_id": emp["id"], "leave_type_id": annual, "year": 2026, "days": "5", "reason": "Carried over"})
    assert adj.status_code == 201
    assert float((await _balance(client, h, emp, 2026, "Annual leave"))["remaining"]) == 26
    assert (await client.post("/api/v1/leave/adjustments", headers=h, json={"employee_id": emp["id"], "leave_type_id": types["Unpaid leave"]["id"], "year": 2026, "days": "2", "reason": "x"})).status_code == 422
    newer = (await client.post("/api/v1/employees", headers=h, json={"full_name": "July Joiner", "hire_date": "2026-07-01"})).json()
    assert float((await _balance(client, h, newer, 2026, "Annual leave"))["entitlement"]) == 10.5    # about half a year
    assert float((await _balance(client, h, newer, 2025, "Annual leave"))["entitlement"]) == 0


async def test_reject_cancel_and_organisation_isolation(client):
    h, emp, types = await _setup(client, "Leave Farm F", "leave6@example.com")
    annual = types["Annual leave"]["id"]
    a = (await client.post("/api/v1/leave/requests", headers=h, json={"employee_id": emp["id"], "leave_type_id": annual, "start_date": "2030-03-04", "end_date": "2030-03-08", "approve_now": True})).json()
    assert a["status"] == "approved"
    cancelled = await client.post(f"/api/v1/leave/requests/{a['id']}/cancel", headers=h, json={"note": "Plans changed"})
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert float((await _balance(client, h, emp, 2030, "Annual leave"))["taken"]) == 0                 # the days come back
    b = (await client.post("/api/v1/leave/requests", headers=h, json={"employee_id": emp["id"], "leave_type_id": annual, "start_date": "2030-03-04", "end_date": "2030-03-05"})).json()
    assert (await client.post(f"/api/v1/leave/requests/{b['id']}/reject", headers=h, json={"note": "Busy week"})).json()["status"] == "rejected"
    other = await _owner(client, "Leave Farm G", "leave7@example.com")
    assert (await client.post(f"/api/v1/leave/requests/{b['id']}/approve", headers=other, json={})).status_code == 404
    assert (await client.post("/api/v1/leave/requests", headers=other, json={"employee_id": emp["id"], "leave_type_id": annual, "start_date": "2030-03-04", "end_date": "2030-03-05"})).status_code == 404
    old = (await client.post("/api/v1/leave/requests", headers=h, json={"employee_id": emp["id"], "leave_type_id": annual, "start_date": "2026-03-02", "end_date": "2026-03-03", "approve_now": True})).json()
    assert (await client.post(f"/api/v1/leave/requests/{old['id']}/cancel", headers=h, json={})).status_code == 409    # already over
