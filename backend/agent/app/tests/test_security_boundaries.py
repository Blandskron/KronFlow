from io import BytesIO
import zipfile

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.core.config import Settings
from app.core.security import CurrentPrincipal, get_current_principal
from app.core.tenant import resolve_tenant
from app.infrastructure.document_processing.extractor import DocumentExtractionError, extract_text_from_upload
from app.main import app


def request(path="/api/v1/context/documents/upload"):
    return Request({"type": "http", "method": "POST", "path": path, "headers": []})


def test_a_token_is_never_replaced_by_the_development_header():
    settings = Settings(_env_file=None, allow_insecure_tenant_header=True)
    assert get_current_principal(request(), None, "1", settings).tenant_id == "1"
    for credential in ("Bearer invalid", "Bearer a.b.c", "Basic abc"):
        with pytest.raises(HTTPException) as error:
            get_current_principal(request(), credential, "1", settings)
        assert error.value.status_code == 401


def test_viewer_rejected_before_context_write_and_authorized_user_keeps_access(monkeypatch):
    viewer = CurrentPrincipal("1", "1", ["VIEWER"], ["users.read"], {"token_type": "access"})
    monkeypatch.setitem(app.dependency_overrides, get_current_principal, lambda: viewer)
    response = TestClient(app).post("/api/v1/context/documents/upload", json={"title": "Test", "filename": "test.txt", "content": "Should not be stored"})
    assert response.status_code == 403
    editor = CurrentPrincipal("1", "1", ["MANAGER"], ["agents.create"], {"token_type": "access"})
    assert resolve_tenant(request(), editor).tenant_id == "1"


def docx(xml):
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()


def test_docx_expansion_complexity_and_entities_are_bounded():
    assert "Hello" in extract_text_from_upload("normal.docx", docx('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:t>Hello</w:t></w:p></w:document>'))
    for xml in (b" " * (8 * 1024 * 1024 + 1), b"<a>" * 65 + b"</a>" * 65, b'<!DOCTYPE a [<!ENTITY x "text">]><a>&x;</a>'):
        with pytest.raises(DocumentExtractionError):
            extract_text_from_upload("malformed.docx", docx(xml))


def test_oversized_and_chunked_context_body_rejected_before_parsing():
    client = TestClient(app)
    body = b"x" * (5_242_880 + 65_537)
    for content in (body, iter([body[:3_000_000], body[3_000_000:]])):
        result = client.post("/api/v1/context/documents/upload", content=content, headers={"Content-Type": "application/json"})
        assert result.status_code == 413
        assert result.headers["X-Correlation-ID"]
        assert result.json()["status"] == 413


def test_pdf_accepts_escaped_parentheses_and_rejects_unclosed_literal():
    assert extract_text_from_upload("test.pdf", br"BT (Hello \(world\)) Tj ET") == "Hello (world)"
    with pytest.raises(DocumentExtractionError):
        extract_text_from_upload("test.pdf", b"(" * 100_000)
