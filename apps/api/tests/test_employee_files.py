"""Employee photo and document files: stored privately, checked by content, never served without permission."""
import io

import pytest
from PIL import Image

from tests.test_roles_management import _owner, _roles, _staff

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (320, 240), (30, 120, 60)).save(buf, "PNG")
    return buf.getvalue()


async def _employee_with_document(client, h):
    emp = (await client.post("/api/v1/employees", headers=h, json={"full_name": "Files Person"})).json()
    doc = (await client.post(f"/api/v1/employees/{emp['id']}/documents", headers=h, json={"document_type": "contract", "title": "Contract"})).json()
    return emp, doc


async def test_attach_download_and_remove_a_document_file(client):
    h = await _owner(client, "Files Farm A", "files1@example.com")
    emp, doc = await _employee_with_document(client, h)
    url = f"/api/v1/employees/{emp['id']}/documents/{doc['id']}/file"
    up = await client.post(url, headers=h, files={"file": ("../../signed contract.pdf", PDF, "application/pdf")})
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["has_file"] is True and body["file_content_type"] == "application/pdf" and body["file_size"] == len(PDF)
    assert body["file_name"] == "signed contract.pdf"                       # any path in the name is dropped

    dl = await client.get(url, headers=h)
    assert dl.status_code == 200 and dl.content == PDF and dl.headers["content-type"] == "application/pdf"
    assert "attachment" in dl.headers["content-disposition"] and "no-store" in dl.headers["cache-control"]
    assert dl.headers["x-content-type-options"] == "nosniff"

    detail = (await client.get(f"/api/v1/employees/{emp['id']}", headers=h)).json()
    assert detail["documents"][0]["has_file"] is True and "file_data" not in detail["documents"][0]

    assert (await client.delete(url, headers=h)).status_code == 204
    assert (await client.get(url, headers=h)).status_code == 404
    assert (await client.get(f"/api/v1/employees/{emp['id']}", headers=h)).json()["documents"][0]["has_file"] is False


async def test_only_pdf_and_images_are_accepted_and_size_is_limited(client):
    h = await _owner(client, "Files Farm B", "files2@example.com")
    emp, doc = await _employee_with_document(client, h)
    url = f"/api/v1/employees/{emp['id']}/documents/{doc['id']}/file"
    exe = await client.post(url, headers=h, files={"file": ("invoice.pdf", b"MZ\x90\x00 not really a pdf", "application/pdf")})
    assert exe.status_code == 415                                            # the name says pdf, the bytes say otherwise
    assert (await client.post(url, headers=h, files={"file": ("a.pdf", b"", "application/pdf")})).status_code == 400
    big = await client.post(url, headers=h, files={"file": ("big.pdf", b"%PDF-" + b"0" * (5 * 1024 * 1024), "application/pdf")})
    assert big.status_code == 413
    assert (await client.post(url, headers=h, files={"file": ("scan.png", _png(), "image/png")})).status_code == 200


async def test_files_are_private_to_the_organisation_and_need_a_login(client):
    h = await _owner(client, "Files Farm C", "files3@example.com")
    emp, doc = await _employee_with_document(client, h)
    url = f"/api/v1/employees/{emp['id']}/documents/{doc['id']}/file"
    await client.post(url, headers=h, files={"file": ("c.pdf", PDF, "application/pdf")})
    other = await _owner(client, "Files Farm D", "files4@example.com")
    assert (await client.get(url, headers=other)).status_code == 404
    assert (await client.post(url, headers=other, files={"file": ("c.pdf", PDF, "application/pdf")})).status_code == 404
    assert (await client.get(url)).status_code in (401, 403)                 # no token at all


async def test_a_role_without_employee_permission_cannot_download(client):
    h = await _owner(client, "Files Farm E", "files5@example.com")
    emp, doc = await _employee_with_document(client, h)
    url = f"/api/v1/employees/{emp['id']}/documents/{doc['id']}/file"
    await client.post(url, headers=h, files={"file": ("c.pdf", PDF, "application/pdf")})
    worker = await _staff(client, h, (await _roles(client, h))["Farm Worker"]["id"], "worker-files@example.com")
    assert (await client.get(url, headers=worker)).status_code == 403
    assert (await client.get(f"/api/v1/employees/{emp['id']}/photo", headers=worker)).status_code == 403


async def test_employee_photo(client):
    h = await _owner(client, "Files Farm F", "files6@example.com")
    emp = (await client.post("/api/v1/employees", headers=h, json={"full_name": "Photo Person"})).json()
    assert emp["has_photo"] is False
    assert (await client.get(f"/api/v1/employees/{emp['id']}/photo", headers=h)).status_code == 404
    assert (await client.put(f"/api/v1/employees/{emp['id']}/photo", headers=h, files={"file": ("x.pdf", PDF, "application/pdf")})).status_code == 415

    up = await client.put(f"/api/v1/employees/{emp['id']}/photo", headers=h, files={"file": ("me.png", _png(), "image/png")})
    assert up.status_code == 200 and up.json()["has_photo"] is True
    full = await client.get(f"/api/v1/employees/{emp['id']}/photo", headers=h)
    thumb = await client.get(f"/api/v1/employees/{emp['id']}/photo?thumb=true", headers=h)
    assert full.status_code == thumb.status_code == 200
    assert full.content[:3] == b"\xff\xd8\xff" and thumb.content[:3] == b"\xff\xd8\xff"          # re-saved as JPEG
    assert "no-store" in full.headers["cache-control"]
    listed = (await client.get("/api/v1/employees", headers=h)).json()[0]
    assert listed["has_photo"] is True and listed["photo_updated_at"]
    assert "photo_data" not in listed

    assert (await client.delete(f"/api/v1/employees/{emp['id']}/photo", headers=h)).status_code == 204
    assert (await client.get(f"/api/v1/employees/{emp['id']}", headers=h)).json()["has_photo"] is False
