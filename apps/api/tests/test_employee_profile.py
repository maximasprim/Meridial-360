"""Employee bio-data: personal and identification details, next of kin / emergency contacts / dependants, documents."""
from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.asyncio


async def _register(client, org_name: str, email: str):
    reg = await client.post("/api/v1/auth/register", json={
        "organization_name": org_name, "full_name": "Owner", "email": email, "password": "supersecret123"})
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}


async def _employee(client, h, name="James Mwangi", **extra):
    r = await client.post("/api/v1/employees", headers=h, json={"full_name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _detail(client, h, emp_id):
    r = await client.get(f"/api/v1/employees/{emp_id}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_full_bio_data_record_can_be_saved_and_read_back(client):
    h = await _register(client, "Bio Farm A", "bio1@example.com")
    emp = await _employee(client, h, phone="0712345678", date_of_birth="1990-05-17", gender="male", marital_status="married",
                          nationality="Kenyan", national_id_number="12345678", tax_pin="a001234567b",
                          social_security_number="NSSF-001", health_insurance_number="SHA-77",
                          residential_address="Plot 5, Isinya", county="Kajiado", alternative_phone="0722000111",
                          payment_method="mobile_money", mobile_money_number="0712345678",
                          basic_pay="25000", pay_frequency="monthly", contract_end_date="2030-12-31", hire_date="2024-01-15")
    d = await _detail(client, h, emp["id"])
    assert d["date_of_birth"] == "1990-05-17" and d["gender"] == "male" and d["county"] == "Kajiado"
    assert d["national_id_number"] == "12345678" and d["tax_pin"] == "A001234567B"          # PIN is stored in capitals
    assert float(d["basic_pay"]) == 25000 and d["pay_frequency"] == "monthly" and d["payment_method"] == "mobile_money"
    assert d["contacts"] == [] and d["documents"] == []

    patched = await client.patch(f"/api/v1/employees/{emp['id']}", headers=h, json={"blood_group": "O+", "skills": "Milking, AI", "county": None})
    assert patched.status_code == 200, patched.text
    d = await _detail(client, h, emp["id"])
    assert d["blood_group"] == "O+" and d["skills"] == "Milking, AI" and d["county"] is None


async def test_the_list_does_not_carry_the_sensitive_details(client):
    h = await _register(client, "Bio Farm B", "bio2@example.com")
    await _employee(client, h, national_id_number="99887766", tax_pin="A00", bank_account_number="0011223344", basic_pay="30000")
    row = (await client.get("/api/v1/employees", headers=h)).json()[0]
    for private in ("national_id_number", "tax_pin", "bank_account_number", "basic_pay", "date_of_birth", "contacts"):
        assert private not in row


async def test_validation(client):
    h = await _register(client, "Bio Farm C", "bio3@example.com")
    bad = lambda **kw: client.post("/api/v1/employees", headers=h, json={"full_name": "X", **kw})
    assert (await bad(gender="robot")).status_code == 422
    assert (await bad(payment_method="cheque")).status_code == 422
    assert (await bad(date_of_birth=(date.today() + timedelta(days=5)).isoformat())).status_code == 422
    assert (await bad(basic_pay="-5")).status_code == 422
    assert (await bad(hire_date="2024-06-01", contract_end_date="2024-01-01")).status_code == 422


async def test_one_national_id_one_current_employee(client):
    h = await _register(client, "Bio Farm D", "bio4@example.com")
    a = await _employee(client, h, "First", national_id_number="55555555")
    clash = await client.post("/api/v1/employees", headers=h, json={"full_name": "Second", "national_id_number": "55555555"})
    assert clash.status_code == 409 and "First" in clash.json()["detail"]
    other = await _employee(client, h, "Third", national_id_number="66666666")
    assert (await client.patch(f"/api/v1/employees/{other['id']}", headers=h, json={"national_id_number": "55555555"})).status_code == 409
    # once the first one has left, the number can be used again (a worker who returns)
    assert (await client.patch(f"/api/v1/employees/{a['id']}/status", headers=h, json={"status": "terminated"})).status_code == 200
    assert (await client.post("/api/v1/employees", headers=h, json={"full_name": "Returner", "national_id_number": "55555555"})).status_code == 201


async def test_next_of_kin_emergency_contacts_and_dependants(client):
    h = await _register(client, "Bio Farm E", "bio5@example.com")
    emp = await _employee(client, h)
    base = f"/api/v1/employees/{emp['id']}/contacts"
    first = await client.post(base, headers=h, json={"contact_type": "next_of_kin", "full_name": "Mary Mwangi", "relationship": "spouse", "phone": "0700111222"})
    assert first.status_code == 201, first.text
    assert first.json()["is_primary"] is True and first.json()["relationship"] == "spouse"     # first of its type is primary
    second = await client.post(base, headers=h, json={"contact_type": "next_of_kin", "full_name": "John Mwangi", "relationship": "brother", "phone": "0700333444"})
    assert second.json()["is_primary"] is False
    assert (await client.post(base, headers=h, json={"contact_type": "emergency_contact", "full_name": "No Phone"})).status_code == 422
    child = await client.post(base, headers=h, json={"contact_type": "dependant", "full_name": "Baby Mwangi", "relationship": "child", "date_of_birth": "2021-03-02"})
    assert child.status_code == 201                                                          # a dependant needs no phone

    switched = await client.patch(f"{base}/{second.json()['id']}", headers=h, json={"is_primary": True})
    assert switched.status_code == 200 and switched.json()["is_primary"] is True
    d = await _detail(client, h, emp["id"])
    kin = {c["full_name"]: c["is_primary"] for c in d["contacts"] if c["contact_type"] == "next_of_kin"}
    assert kin == {"Mary Mwangi": False, "John Mwangi": True}                                 # only one primary per type

    assert (await client.delete(f"{base}/{second.json()['id']}", headers=h)).status_code == 204
    d = await _detail(client, h, emp["id"])
    assert [c["full_name"] for c in d["contacts"] if c["contact_type"] == "next_of_kin"] == ["Mary Mwangi"]
    assert [c["is_primary"] for c in d["contacts"] if c["contact_type"] == "next_of_kin"] == [True]   # promoted


async def test_document_register(client):
    h = await _register(client, "Bio Farm F", "bio6@example.com")
    emp = await _employee(client, h)
    base = f"/api/v1/employees/{emp['id']}/documents"
    soon = (date.today() + timedelta(days=20)).isoformat()
    a = await client.post(base, headers=h, json={"document_type": "driving_licence", "title": "Class BCE licence", "document_number": "DL-1", "expiry_date": soon})
    assert a.status_code == 201, a.text
    assert (await client.post(base, headers=h, json={"document_type": "contract", "title": "Contract", "issue_date": "2024-02-01", "expiry_date": "2024-01-01"})).status_code == 422
    assert (await client.post(base, headers=h, json={"document_type": "passport-ish", "title": "x"})).status_code == 422
    assert (await client.patch(f"{base}/{a.json()['id']}", headers=h, json={"expiry_date": "2031-01-01"})).json()["expiry_date"] == "2031-01-01"
    assert [x["title"] for x in (await _detail(client, h, emp["id"]))["documents"]] == ["Class BCE licence"]
    assert (await client.delete(f"{base}/{a.json()['id']}", headers=h)).status_code == 204
    assert (await _detail(client, h, emp["id"]))["documents"] == []


async def test_profile_completeness_rises_as_gaps_are_filled(client):
    h = await _register(client, "Bio Farm G", "bio7@example.com")
    emp = await _employee(client, h)
    d = await _detail(client, h, emp["id"])
    assert d["profile_completeness"] < 30 and "Next of kin" in d["profile_missing"] and "National ID number" in d["profile_missing"]
    await client.patch(f"/api/v1/employees/{emp['id']}", headers=h, json={
        "phone": "0711", "national_id_number": "1234", "date_of_birth": "1990-01-01", "gender": "female", "residential_address": "Nairobi",
        "job_title": "Milker", "hire_date": "2024-01-01", "tax_pin": "A1", "payment_method": "cash"})
    for kind in ("next_of_kin", "emergency_contact"):
        await client.post(f"/api/v1/employees/{emp['id']}/contacts", headers=h, json={"contact_type": kind, "full_name": "Kin", "phone": "0700"})
    d = await _detail(client, h, emp["id"])
    assert d["profile_completeness"] == 100 and d["profile_missing"] == []


async def test_reporting_line_and_isolation_between_organisations(client):
    h = await _register(client, "Bio Farm H", "bio8@example.com")
    boss = await _employee(client, h, "Boss")
    worker = await _employee(client, h, "Worker", reports_to_id=boss["id"])
    assert (await _detail(client, h, worker["id"]))["reports_to_name"] == "Boss"
    assert (await client.patch(f"/api/v1/employees/{worker['id']}", headers=h, json={"reports_to_id": worker["id"]})).status_code == 400
    assert (await client.patch(f"/api/v1/employees/{boss['id']}", headers=h, json={"reports_to_id": worker["id"]})).status_code == 400   # no loops

    other = await _register(client, "Bio Farm I", "bio9@example.com")
    assert (await client.get(f"/api/v1/employees/{worker['id']}", headers=other)).status_code == 404
    assert (await client.post(f"/api/v1/employees/{worker['id']}/contacts", headers=other, json={"full_name": "X", "phone": "1"})).status_code == 404
    foreign = await client.post("/api/v1/employees", headers=other, json={"full_name": "Spy", "reports_to_id": boss["id"]})
    assert foreign.status_code == 404                                                         # cannot report to another farm's employee
