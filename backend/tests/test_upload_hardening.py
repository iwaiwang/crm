"""Security regression tests for upload validation and /uploads serving hardening."""
from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
import uuid
import zipfile

import pytest
from PIL import Image

from app.config import settings
from app.models.contract import Contract
from app.models.customer import Customer
from app.models.user import User
from app.utils.auth import get_password_hash
from app.utils.upload_security import MAX_AVATAR_SIZE, UPLOAD_CSP

PASSWORD = "secret123"


def _make_image_bytes(fmt: str) -> bytes:
    buf = BytesIO()
    mode = "RGB" if fmt == "JPEG" else "RGBA"
    img = Image.new(mode, (4, 4), color=(12, 34, 56))
    img.save(buf, format=fmt)
    return buf.getvalue()


def _make_docx_bytes() -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
    return buf.getvalue()


async def _create_user(maker, username="alice", role="admin", permissions=None) -> str:
    async with maker() as session:
        user = User(
            id=str(uuid.uuid4()),
            username=username,
            password_hash=get_password_hash(PASSWORD),
            role=role,
            is_active=True,
            menu_permissions=json.dumps(permissions or ["contracts", "certificates", "reimbursements"]),
        )
        session.add(user)
        await session.commit()
        return user.id


async def _auth_headers(client, username="alice") -> dict[str, str]:
    resp = await client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _create_contract(maker) -> str:
    async with maker() as session:
        customer = Customer(id=str(uuid.uuid4()), name="Test Hospital")
        contract = Contract(
            id=str(uuid.uuid4()),
            contract_no=f"HT-{uuid.uuid4().hex[:8]}",
            customer_id=customer.id,
            name="Test Contract",
            amount=1000,
        )
        session.add_all([customer, contract])
        await session.commit()
        return contract.id


@pytest.fixture
def isolated_upload_dir(tmp_path, monkeypatch) -> Path:
    upload_dir = tmp_path / "uploads"
    (upload_dir / "avatars").mkdir(parents=True)
    (upload_dir / "contracts").mkdir(parents=True)
    (upload_dir / "invoices").mkdir(parents=True)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    return upload_dir


# ── POST /api/users/upload-avatar ─────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("filename", "payload", "content_type"),
    [
        ("xss.html", b"<script>alert(1)</script>", "text/html"),
        ("xss.HTM", b"<html><body>hi</body></html>", "text/html"),
        ("xss.xhtml", b"<html xmlns='http://www.w3.org/1999/xhtml'/>", "application/xhtml+xml"),
        ("xss.svg", b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'/>", "image/svg+xml"),
        ("xss.svgz", b"<svg onload='alert(1)'/>", "image/svg+xml"),
        ("shell.php", b"<?php echo 1; ?>", "application/x-httpd-php"),
        ("shell.phtml", b"<?php echo 1; ?>", "text/plain"),
        ("evil.js", b"alert(document.cookie)", "application/javascript"),
        ("evil.mjs", b"export default 1", "application/javascript"),
        ("evil.xml", b"<?xml version='1.0'?><a/>", "application/xml"),
        ("evil.jsp", b"<% out.println(1); %>", "text/plain"),
        ("evil.aspx", b"<%@ Page Language='C#' %>", "text/plain"),
        ("evil.swf", b"FWS\x09payload", "application/x-shockwave-flash"),
        ("avatar.png.html", b"<script>alert(1)</script>", "text/html"),
        ("shell.php.png", _make_image_bytes("PNG"), "image/png"),
        ("xss.html.jpg", _make_image_bytes("JPEG"), "image/jpeg"),
        ("xss.svg.png", _make_image_bytes("PNG"), "image/png"),
        ("fake.jpg.png", _make_image_bytes("PNG"), "image/png"),
        ("../escape.png", _make_image_bytes("PNG"), "image/png"),
        ("sub/escape.png", _make_image_bytes("PNG"), "image/png"),
        ("disguised.png", b"<!doctype html><script>alert(1)</script>", "image/png"),
        ("disguised.jpg", b"<svg onload='alert(1)'></svg>", "image/jpeg"),
        ("disguised.webp", b"<?php system($_GET['c']); ?>", "image/webp"),
        ("mismatch.png", _make_image_bytes("JPEG"), "image/png"),
        ("mismatch.jpg", _make_image_bytes("PNG"), "image/jpeg"),
        ("empty.png", b"", "image/png"),
    ],
)
async def test_upload_avatar_rejects_active_double_ext_and_disguised_files(
    client, db_session_maker, isolated_upload_dir, filename, payload, content_type
):
    await _create_user(db_session_maker)
    headers = await _auth_headers(client)

    resp = await client.post(
        "/api/users/upload-avatar",
        headers=headers,
        files={"file": (filename, payload, content_type)},
    )
    assert resp.status_code == 400, f"{filename} unexpectedly returned {resp.status_code}: {resp.text}"
    assert list((isolated_upload_dir / "avatars").iterdir()) == []


@pytest.mark.asyncio
async def test_upload_avatar_rejects_oversized_file(client, db_session_maker, isolated_upload_dir):
    await _create_user(db_session_maker)
    headers = await _auth_headers(client)
    oversized = _make_image_bytes("PNG") + (b"\x00" * (MAX_AVATAR_SIZE + 1))

    resp = await client.post(
        "/api/users/upload-avatar",
        headers=headers,
        files={"file": ("big.png", oversized, "image/png")},
    )
    assert resp.status_code == 413
    assert list((isolated_upload_dir / "avatars").iterdir()) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("filename", "fmt", "expected_ext", "expected_mime"),
    [
        ("avatar.png", "PNG", ".png", "image/png"),
        ("avatar.jpg", "JPEG", ".jpg", "image/jpeg"),
        ("avatar.jpeg", "JPEG", ".jpg", "image/jpeg"),
        ("avatar.gif", "GIF", ".gif", "image/gif"),
        ("avatar.webp", "WEBP", ".webp", "image/webp"),
    ],
)
async def test_upload_avatar_accepts_valid_raster_images_and_serves_safely(
    client, db_session_maker, isolated_upload_dir, filename, fmt, expected_ext, expected_mime
):
    await _create_user(db_session_maker)
    headers = await _auth_headers(client)
    data = _make_image_bytes(fmt)

    resp = await client.post(
        "/api/users/upload-avatar",
        headers=headers,
        files={"file": (filename, data, expected_mime)},
    )
    assert resp.status_code == 200, resp.text
    avatar_url = resp.json()["avatar"]
    assert avatar_url.startswith("/uploads/avatars/")
    assert avatar_url.endswith(expected_ext)
    saved_name = Path(avatar_url).name
    uuid.UUID(Path(saved_name).stem)

    served = await client.get(avatar_url)
    assert served.status_code == 200
    assert served.headers["x-content-type-options"] == "nosniff"
    assert served.headers["content-security-policy"] == UPLOAD_CSP
    assert "content-disposition" not in served.headers
    assert served.headers["content-type"].startswith(expected_mime)


# ── Other Upload Endpoints ────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("doc_type", ["contract", "invoice"])
@pytest.mark.parametrize(
    ("filename", "payload"),
    [
        ("xss.html", b"<script>alert(1)</script>"),
        ("xss.svg", b"<svg onload=alert(1)/>"),
        ("shell.php", b"<?php echo 1; ?>"),
        ("evil.js", b"alert(1)"),
        ("evil.html.pdf", b"%PDF-1.4 fake"),
        ("disguised.pdf", b"<html><script>alert(1)</script></html>"),
        ("disguised.png", b"<svg onload=alert(1)></svg>"),
    ],
)
async def test_document_upload_rejects_active_and_disguised_files(
    client, db_session_maker, isolated_upload_dir, doc_type, filename, payload
):
    await _create_user(db_session_maker)
    headers = await _auth_headers(client)

    resp = await client.post(
        "/api/document/upload",
        headers=headers,
        data={"type": doc_type},
        files={"file": (filename, payload, "application/octet-stream")},
    )
    assert resp.status_code == 400, f"{doc_type}/{filename}: {resp.status_code} {resp.text}"


@pytest.mark.asyncio
async def test_document_upload_accepts_valid_pdf_and_docx_and_forces_attachment_download(
    client, db_session_maker, isolated_upload_dir
):
    await _create_user(db_session_maker)
    headers = await _auth_headers(client)

    pdf_resp = await client.post(
        "/api/document/upload",
        headers=headers,
        data={"type": "invoice"},
        files={"file": ("inv.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n", "application/pdf")},
    )
    assert pdf_resp.status_code == 200, pdf_resp.text
    pdf_url = pdf_resp.json()["file_url"]
    served_pdf = await client.get(pdf_url)
    assert served_pdf.status_code == 200
    assert served_pdf.headers["x-content-type-options"] == "nosniff"
    assert served_pdf.headers["content-security-policy"] == UPLOAD_CSP
    assert served_pdf.headers["content-disposition"] == "attachment"

    docx_resp = await client.post(
        "/api/document/upload",
        headers=headers,
        data={"type": "contract"},
        files={"file": ("agreement.docx", _make_docx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert docx_resp.status_code == 200, docx_resp.text
    served_docx = await client.get(docx_resp.json()["file_url"])
    assert served_docx.status_code == 200
    assert served_docx.headers["x-content-type-options"] == "nosniff"
    assert served_docx.headers["content-security-policy"] == UPLOAD_CSP
    assert served_docx.headers["content-disposition"] == "attachment"


@pytest.mark.asyncio
async def test_contract_file_upload_rejects_active_files_and_accepts_valid_pdf(
    client, db_session_maker, isolated_upload_dir
):
    await _create_user(db_session_maker)
    contract_id = await _create_contract(db_session_maker)
    headers = await _auth_headers(client)

    for bad_name, bad_bytes in [
        ("xss.html", b"<script>alert(1)</script>"),
        ("xss.svg", b"<svg onload=alert(1)/>"),
        ("shell.php", b"<?php echo 1; ?>"),
        ("evil.html.pdf", b"%PDF-1.4\n"),
        ("fake.pdf", b"<html><body>not pdf</body></html>"),
        ("fake.png", b"<html><body>not png</body></html>"),
    ]:
        resp = await client.post(
            f"/api/contracts/{contract_id}/files",
            headers=headers,
            files={"file": (bad_name, bad_bytes, "application/octet-stream")},
        )
        assert resp.status_code == 400, f"{bad_name}: {resp.status_code} {resp.text}"

    ok_resp = await client.post(
        f"/api/contracts/{contract_id}/files",
        headers=headers,
        files={"file": ("signed.pdf", b"%PDF-1.7\n%ok\n", "application/pdf")},
    )
    assert ok_resp.status_code == 200, ok_resp.text


@pytest.mark.asyncio
async def test_certificate_key_import_rejects_active_web_payload(client, db_session_maker):
    await _create_user(db_session_maker, role="admin")
    headers = await _auth_headers(client)

    resp = await client.post(
        "/api/certificates/signing-key/import",
        headers=headers,
        files={
            "private_key": ("xss.html", b"<script>alert(1)</script>", "text/html"),
            "public_key": ("xss.js", b"alert(1)", "application/javascript"),
        },
    )
    assert resp.status_code == 400


# ── /uploads Static Serving Hardening ─────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "filename",
    [
        "legacy.html",
        "legacy.htm",
        "UPPER.HTML",
        "legacy.xhtml",
        "legacy.svg",
        "UPPER.SVG",
        "legacy.svgz",
        "legacy.js",
        "UPPER.JS",
        "legacy.mjs",
        "legacy.php",
        "UPPER.PHP",
        "legacy.phtml",
        "legacy.xml",
        "legacy.jsp",
        "legacy.asp",
        "legacy.aspx",
        "legacy.swf",
        "double.html.png",
        ".DS_Store",
        ".htaccess",
        "unknown.bin",
    ],
)
async def test_uploads_blocks_preexisting_active_and_disallowed_files(
    client, isolated_upload_dir, filename
):
    target = isolated_upload_dir / "avatars" / filename
    target.write_bytes(b"<script>alert('xss')</script>")

    for method in ("GET", "HEAD"):
        resp = await client.request(method, f"/uploads/avatars/{filename}")
        assert resp.status_code in (403, 404), f"{method} {filename} -> {resp.status_code}"
        assert resp.status_code == 403
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["content-security-policy"] == UPLOAD_CSP


@pytest.mark.asyncio
async def test_uploads_missing_allowed_file_returns_404_with_security_headers(
    client, isolated_upload_dir
):
    resp = await client.get("/uploads/avatars/does-not-exist.png")
    assert resp.status_code == 404
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["content-security-policy"] == UPLOAD_CSP


@pytest.mark.asyncio
async def test_uploads_legitimate_raster_and_document_headers(client, isolated_upload_dir):
    png_path = isolated_upload_dir / "avatars" / "safe.png"
    png_path.write_bytes(_make_image_bytes("PNG"))
    pdf_path = isolated_upload_dir / "invoices" / "safe.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n")

    png_resp = await client.get("/uploads/avatars/safe.png")
    assert png_resp.status_code == 200
    assert png_resp.headers["x-content-type-options"] == "nosniff"
    assert png_resp.headers["content-security-policy"] == UPLOAD_CSP
    assert "content-disposition" not in png_resp.headers

    pdf_resp = await client.get("/uploads/invoices/safe.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["x-content-type-options"] == "nosniff"
    assert pdf_resp.headers["content-security-policy"] == UPLOAD_CSP
    assert pdf_resp.headers["content-disposition"] == "attachment"
