import hashlib
import io
import os
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from scaner.core.config import settings  # noqa: E402
from scaner.db.models import Base, Document, User, Workspace, WorkspaceMember  # noqa: E402
from scaner.db.session import SessionLocal, engine  # noqa: E402
from scaner.main import app  # noqa: E402
from scaner.modules.identity_access.service import _hasher  # noqa: E402

MARKER = b"SYNTHETIC-MARKER-TEXT-12345"


def make_png() -> bytes:
    img = Image.new("RGB", (400, 300), (240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue() + MARKER  # trailing bytes; Pillow still verifies


def make_pdf() -> bytes:
    from pypdf import PdfWriter
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        if c.get("/api/v1/auth/setup-status").json()["needs_setup"]:
            c.post("/api/v1/auth/setup", json={
                "username": "admin", "display_name": "Synthetic Admin",
                "password": "synthetic-test-password",
                "workspace_name": "Professional Workspace"})
        r = c.post("/api/v1/auth/login", json={
            "username": "admin", "password": "synthetic-test-password"})
        c.headers["x-csrf-token"] = r.json()["csrf_token"]
        yield c


def test_upload_list_preview_download_integrity_encrypted(client):
    png = make_png()
    r = client.post("/api/v1/documents",
                    files={"file": ("synthetic-card.png", png, "image/png")},
                    data={"title": "Synthetic Card", "document_type": "generic"})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["current_version"]["sha256"] == hashlib.sha256(png).hexdigest()
    assert doc["storage_area"] == "persistent"
    # encrypted at rest: no plaintext marker anywhere under data dir
    for path in Path(settings.data_dir).rglob("*.enc"):
        assert MARKER not in path.read_bytes()
    listing = client.get("/api/v1/documents", params={"search": "Synthetic"}).json()
    assert any(d["id"] == doc["id"] for d in listing["documents"])
    preview = client.get(f"/api/v1/documents/{doc['id']}/preview")
    assert preview.status_code == 200 and preview.content == png
    download = client.get(f"/api/v1/documents/{doc['id']}/download")
    assert download.status_code == 200 and download.content == png
    integrity = client.get(f"/api/v1/documents/{doc['id']}/integrity").json()
    assert integrity["all_match"] is True
    # derivative version keeps original immutable
    pdf = make_pdf()
    r = client.post(f"/api/v1/documents/{doc['id']}/versions",
                    files={"file": ("derivative.pdf", pdf, "application/pdf")},
                    data={"operation": "converted_pdf"})
    assert r.status_code == 201 and r.json()["version_no"] == 2
    integrity = client.get(f"/api/v1/documents/{doc['id']}/integrity").json()
    assert integrity["all_match"] is True and len(integrity["versions"]) == 2
    client.app.state.doc_id = doc["id"]


def test_invalid_files_fail_safely(client):
    r = client.post("/api/v1/documents",
                    files={"file": ("evil.exe", b"MZ" + b"\x00" * 100,
                                    "application/octet-stream")})
    assert r.status_code == 415
    r = client.post("/api/v1/documents",
                    files={"file": ("fake.png", b"\x89PNG\r\n\x1a\nnot-a-png",
                                    "image/png")})
    assert r.status_code == 422
    r = client.post("/api/v1/documents",
                    files={"file": ("fake.pdf", b"%PDF-1.4 garbage",
                                    "application/pdf")})
    assert r.status_code == 422


def test_unauthorized_and_cross_workspace(client):
    doc_id = client.app.state.doc_id
    with TestClient(app) as anon:
        assert anon.get("/api/v1/documents").status_code == 401
        assert anon.get(f"/api/v1/documents/{doc_id}/download").status_code == 401
    # second workspace + viewer user created directly (synthetic)
    with SessionLocal() as db:
        ws = Workspace(name="Other Workspace")
        user = User(username="other-viewer", display_name="Other",
                    password_hash=_hasher.hash("synthetic-other-password"))
        db.add_all([ws, user])
        db.flush()
        db.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role="viewer"))
        db.commit()
    with TestClient(app) as other:
        r = other.post("/api/v1/auth/login", json={
            "username": "other-viewer", "password": "synthetic-other-password"})
        assert r.status_code == 200
        assert other.get(f"/api/v1/documents/{doc_id}").status_code == 404
        assert other.get(f"/api/v1/documents/{doc_id}/preview").status_code == 404
        assert other.get("/api/v1/documents").json()["documents"] == []


def test_temporary_area_and_delete_permissions(client):
    r = client.post("/api/v1/documents",
                    files={"file": ("temp.png", make_png(), "image/png")},
                    data={"title": "Temp Doc", "storage_area": "temporary"})
    assert r.status_code == 201
    temp = r.json()
    assert temp["storage_area"] == "temporary" and temp["expires_at"]
    # stored under quick-tools boundary, not vault
    assert list((Path(settings.data_dir) / "quick-tools").rglob("*.enc"))
    # admin can delete; content shredded
    r = client.delete(f"/api/v1/documents/{temp['id']}")
    assert r.status_code == 200
    assert client.get(f"/api/v1/documents/{temp['id']}").status_code == 404
    # legal hold blocks deletion
    with SessionLocal() as db:
        doc = db.get(Document, client.app.state.doc_id)
        doc.legal_hold = True
        db.commit()
    assert client.delete(
        f"/api/v1/documents/{client.app.state.doc_id}").status_code == 409
    with SessionLocal() as db:
        doc = db.get(Document, client.app.state.doc_id)
        doc.legal_hold = False
        db.commit()
