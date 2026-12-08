"""Payroll runs end to end: settings, recurring pay items, daily-rate and monthly staff, unpaid leave, approval, posting to Finance."""
from datetime import date, timedelta

import pytest

from tests.test_roles_management import _owner, _roles, _staff

pytestmark = pytest.mark.asyncio


def _previous_month() -> tuple[int, int, date]:
    last = date.today().replace(day=1) - timedelta(days=1)
    return last.year, last.month, last.replace(day=1)


async def _employee(client, h, name, pay, frequency="monthly", **extra):
    r = await client.post("/api/v1/employees", headers=h, json={"full_name": name, "hire_date": "2020-01-01", "basic_pay": pay, "pay_frequency": frequency, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _run(client, h):
    year, month, _ = _previous_month()
    r = await client.post("/api/v1/payroll/runs", headers=h, json={"year": year, "month": month})
    assert r.status_code == 201, r.text
    return r.json()


def _slip(run, name):
    return next(p for p in run["payslips"] if p["employee_name"] == name)


async def test_a_monthly_salary_is_worked_out_to_the_shilling(client):
    h = await _owner(client, "Pay Farm A", "pay1@example.com")
    await _employee(client, h, "Salaried Sam", "100000")
    run = await _run(client, h)
    p = _slip(run, "Salaried Sam")
    assert (float(p["gross_pay"]), float(p["paye"]), float(p["nssf_employee"]), float(p["shif"]), float(p["housing_levy_employee"])) == (100000, 19308.35, 6000, 2750, 1500)
    assert float(p["net_pay"]) == 70441.65
    assert run["status"] == "draft" and run["employee_count"] == 1 and float(run["total_net"]) == 70441.65
    assert float(run["total_employer_cost"]) == 107550                       # pay + employer NSSF 6,000 + housing levy 1,500 + NITA 50


async def test_a_daily_rate_worker_is_paid_for_the_days_recorded(client):
    h = await _owner(client, "Pay Farm B", "pay2@example.com")
    emp = await _employee(client, h, "Daily Dan", "1500", "daily")
    year, month, first = _previous_month()
    for d in range(10):
        await client.put(f"/api/v1/attendance/{emp['id']}/{(first + timedelta(days=d)).isoformat()}", headers=h, json={"status": "present"})
    await client.put(f"/api/v1/attendance/{emp['id']}/{(first + timedelta(days=11)).isoformat()}", headers=h, json={"status": "half_day"})
    p = _slip(await _run(client, h), "Daily Dan")
    assert float(p["days_paid"]) == 10.5 and float(p["gross_pay"]) == 15750


async def test_no_attendance_means_no_pay_and_a_warning(client):
    h = await _owner(client, "Pay Farm C", "pay3@example.com")
    await _employee(client, h, "Ghost Gary", "1500", "daily")
    p = _slip(await _run(client, h), "Ghost Gary")
    assert float(p["gross_pay"]) == 0 and "No attendance" in p["warnings"]


async def test_unpaid_leave_is_deducted_from_a_monthly_salary(client):
    h = await _owner(client, "Pay Farm D", "pay4@example.com")
    emp = await _employee(client, h, "Leave Lena", "26000")
    types = {t["name"]: t for t in (await client.get("/api/v1/leave/types", headers=h)).json()}
    _, _, first = _previous_month()
    monday = first + timedelta(days=(7 - first.weekday()) % 7)
    r = await client.post("/api/v1/leave/requests", headers=h, json={"employee_id": emp["id"], "leave_type_id": types["Unpaid leave"]["id"],
                                                                     "start_date": monday.isoformat(), "end_date": (monday + timedelta(days=1)).isoformat(), "approve_now": True})
    assert r.status_code == 201, r.text
    p = _slip(await _run(client, h), "Leave Lena")
    assert float(p["basic_earned"]) == 24000 and "unpaid leave" in p["warnings"]       # 2 of 26 days off 26,000


async def test_recurring_pay_items_and_one_off_lines(client):
    h = await _owner(client, "Pay Farm E", "pay5@example.com")
    emp = await _employee(client, h, "Allowance Ann", "50000")
    assert (await client.post("/api/v1/payroll/pay-items", headers=h, json={"employee_id": emp["id"], "kind": "earning", "label": "Housing allowance", "amount": "10000"})).status_code == 201
    assert (await client.post("/api/v1/payroll/pay-items", headers=h, json={"employee_id": emp["id"], "kind": "deduction", "label": "SACCO", "amount": "2000"})).status_code == 201
    run = await _run(client, h)
    p = _slip(run, "Allowance Ann")
    assert float(p["gross_pay"]) == 60000 and float(p["other_deductions"]) == 2000
    detail = (await client.get(f"/api/v1/payroll/payslips/{p['id']}", headers=h)).json()
    assert {a["label"] for a in detail["adjustments"]} == {"Housing allowance", "SACCO"}

    added = await client.post(f"/api/v1/payroll/payslips/{p['id']}/adjustments", headers=h, json={"kind": "reimbursement", "label": "Fuel refund", "amount": "1500"})
    assert added.status_code == 201 and float(added.json()["reimbursements"]) == 1500
    assert float(added.json()["net_pay"]) == pytest.approx(float(p["net_pay"]) + 1500)   # added to take-home, not taxed
    fuel = next(a for a in added.json()["adjustments"] if a["label"] == "Fuel refund")
    removed = await client.delete(f"/api/v1/payroll/payslips/{p['id']}/adjustments/{fuel['id']}", headers=h)
    assert removed.status_code == 200 and float(removed.json()["net_pay"]) == pytest.approx(float(p["net_pay"]))
    recalculated = await client.post(f"/api/v1/payroll/runs/{run['id']}/recalculate", headers=h)
    assert float(_slip(recalculated.json(), "Allowance Ann")["gross_pay"]) == 60000       # recurring lines are not doubled


async def test_statutory_deductions_can_be_switched_off_for_one_person(client):
    h = await _owner(client, "Pay Farm F", "pay6@example.com")
    await _employee(client, h, "Exempt Eve", "40000", statutory_deductions=False)
    p = _slip(await _run(client, h), "Exempt Eve")
    assert float(p["net_pay"]) == 40000 and float(p["paye"]) == 0 and "switched off" in p["warnings"]


async def test_approve_pay_and_the_finance_posting(client):
    h = await _owner(client, "Pay Farm G", "pay7@example.com")
    await _employee(client, h, "Paid Pete", "100000")
    run = await _run(client, h)
    assert (await client.post(f"/api/v1/payroll/runs/{run['id']}/pay", headers=h)).status_code == 409          # not approved yet
    approved = await client.post(f"/api/v1/payroll/runs/{run['id']}/approve", headers=h)
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    slip = approved.json()["payslips"][0]
    assert (await client.post(f"/api/v1/payroll/payslips/{slip['id']}/adjustments", headers=h, json={"kind": "earning", "label": "Bonus", "amount": "1"})).status_code == 409   # locked
    assert (await client.delete(f"/api/v1/payroll/runs/{run['id']}", headers=h)).status_code == 409

    reopened = await client.post(f"/api/v1/payroll/runs/{run['id']}/reopen", headers=h)
    assert reopened.json()["status"] == "draft"
    await client.post(f"/api/v1/payroll/runs/{run['id']}/approve", headers=h)
    paid = await client.post(f"/api/v1/payroll/runs/{run['id']}/pay", headers=h)
    assert paid.status_code == 200 and paid.json()["status"] == "paid" and paid.json()["paid_at"]
    labour = (await client.get("/api/v1/finance/transactions", headers=h, params={"category": "labour"})).json()
    assert len(labour) == 1 and float(labour[0]["amount"]) == 107550 and labour[0]["transaction_type"] == "expense"
    assert (await client.post(f"/api/v1/payroll/runs/{run['id']}/pay", headers=h)).status_code == 409          # never booked twice
    assert (await client.post(f"/api/v1/payroll/runs/{run['id']}/reopen", headers=h)).status_code == 409


async def test_run_rules(client):
    h = await _owner(client, "Pay Farm H", "pay8@example.com")
    nobody = await client.post("/api/v1/payroll/runs", headers=h, json={"year": date.today().year, "month": date.today().month})
    assert nobody.status_code == 422                                          # nobody has pay set yet
    broke = await _employee(client, h, "Debt Dora", "10000")
    run = await _run(client, h)
    assert (await client.post("/api/v1/payroll/runs", headers=h, json={"year": run["period_year"], "month": run["period_month"]})).status_code == 409   # one run a month
    future = date.today() + timedelta(days=62)
    assert (await client.post("/api/v1/payroll/runs", headers=h, json={"year": future.year, "month": future.month})).status_code == 422
    slip = run["payslips"][0]
    await client.post(f"/api/v1/payroll/payslips/{slip['id']}/adjustments", headers=h, json={"kind": "deduction", "label": "Advance", "amount": "50000"})
    refused = await client.post(f"/api/v1/payroll/runs/{run['id']}/approve", headers=h)
    assert refused.status_code == 422 and "Debt Dora" in refused.json()["detail"]
    assert (await client.delete(f"/api/v1/payroll/payslips/{slip['id']}", headers=h)).status_code == 200            # take them out of the run
    assert (await client.get(f"/api/v1/payroll/runs/{run['id']}", headers=h)).json()["employee_count"] == 0
    assert (await client.delete(f"/api/v1/payroll/runs/{run['id']}", headers=h)).status_code == 204


async def test_skipped_people_are_listed_with_a_reason(client):
    h = await _owner(client, "Pay Farm I", "pay9@example.com")
    await _employee(client, h, "Has Pay", "30000")
    await client.post("/api/v1/employees", headers=h, json={"full_name": "No Pay Set", "hire_date": "2020-01-01"})
    run = await _run(client, h)
    assert [s["employee_name"] for s in run["skipped"]] == ["No Pay Set"] and "basic pay" in run["skipped"][0]["reason"].lower()


async def test_settings_are_editable_and_validated(client):
    h = await _owner(client, "Pay Farm J", "pay10@example.com")
    s = (await client.get("/api/v1/payroll/settings", headers=h)).json()
    assert s["is_default"] is True and float(s["personal_relief"]) == 2400 and float(s["nssf_upper_limit"]) == 108000 and len(s["paye_bands"]) == 5
    s["personal_relief"] = "3000"
    saved = await client.put("/api/v1/payroll/settings", headers=h, json=s)
    assert saved.status_code == 200 and saved.json()["is_default"] is False
    broken = {**s, "paye_bands": [{"up_to": "100", "rate": "10"}, {"up_to": "50", "rate": "20"}, {"up_to": None, "rate": "30"}]}
    assert (await client.put("/api/v1/payroll/settings", headers=h, json=broken)).status_code == 422
    assert (await client.put("/api/v1/payroll/settings", headers=h, json={**s, "nssf_rate": "150"})).status_code == 422


async def test_payslip_pdf_and_the_csv_export(client):
    h = await _owner(client, "Pay Farm K", "pay11@example.com")
    await _employee(client, h, "Export Emma", "80000", tax_pin="a123456789z", national_id_number="22334455")
    run = await _run(client, h)
    pdf = await client.get(f"/api/v1/payroll/payslips/{run['payslips'][0]['id']}/pdf", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and "payslip-" in pdf.headers["content-disposition"]
    csv_text = (await client.get(f"/api/v1/payroll/runs/{run['id']}/export", headers=h)).text
    assert "KRA PIN" in csv_text and "A123456789Z" in csv_text and "22334455" in csv_text and "Export Emma" in csv_text


async def test_payroll_is_for_the_owner_and_stays_inside_the_organisation(client):
    h = await _owner(client, "Pay Farm L", "pay12@example.com")
    await _employee(client, h, "Secret Sue", "90000")
    run = await _run(client, h)
    manager = await _staff(client, h, (await _roles(client, h))["Farm Manager"]["id"], "pay-manager@example.com")
    assert (await client.get("/api/v1/payroll/runs", headers=manager)).status_code == 403
    assert (await client.get(f"/api/v1/payroll/payslips/{run['payslips'][0]['id']}", headers=manager)).status_code == 403
    assert (await client.get("/api/v1/leave/types", headers=manager)).status_code == 200            # a manager still runs leave and attendance
    assert (await client.get("/api/v1/attendance/roster", headers=manager)).status_code == 200
    other = await _owner(client, "Pay Farm M", "pay13@example.com")
    assert (await client.get(f"/api/v1/payroll/runs/{run['id']}", headers=other)).status_code == 404
    assert (await client.get(f"/api/v1/payroll/payslips/{run['payslips'][0]['id']}/pdf", headers=other)).status_code == 404
