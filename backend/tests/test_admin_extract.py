from datetime import datetime
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from rag_backend.extract import ExtractError
from rag_backend.main import app

ORIGIN = "http://127.0.0.1:8000"
PATH = "/admin/documents/7/extract"


@pytest.fixture
def client() -> TestClient:
    return TestClient(app, base_url=ORIGIN)


@pytest.fixture
def extract_document():
    with patch("rag_backend.admin.extract_document", return_value={"chunkCount": 12}) as mock:
        yield mock


def test_page_has_one_form_for_every_extraction(client: TestClient) -> None:
    html = client.get("/admin").text
    assert html.count('id="extract-form"') == 1
    assert """hx-request='{"timeout":420000}'""" in html


@pytest.mark.parametrize(
    ("status", "label"),
    [("uploaded", "Extract"), ("processed", "Extract again"), ("archived", "Extract")],
)
def test_each_document_has_an_extract_button(
    client: TestClient, status: str, label: str
) -> None:
    document = {
        "id": 7,
        "filename": '"><img src=x>.pdf',
        "fileSize": 1,
        "status": status,
        "uploadedAt": datetime(2026, 12, 6),
    }
    with patch("rag_backend.upload.db.list_documents", return_value=[document]):
        html = client.get("/admin/documents").text
    assert f'formaction="{PATH}"' in html
    assert f">{label}</button>" in html
    assert "<img" not in html


@pytest.mark.parametrize(
    ("count", "message"),
    [(1, "Extracted text into 1 chunk."), (12, "Extracted text into 12 chunks.")],
)
def test_reports_chunks_and_asks_the_list_to_refresh(
    client: TestClient, extract_document: Mock, count: int, message: str
) -> None:
    extract_document.return_value = {"chunkCount": count}
    response = client.post(PATH, headers={"Origin": ORIGIN})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["hx-trigger"] == "documents-changed"
    assert response.headers["cache-control"] == "no-store"
    assert "x-admin-fragment" in response.headers
    assert message in response.text
    extract_document.assert_called_once_with(7)


@pytest.mark.parametrize("status", [404, 409, 422, 500, 502])
def test_shows_the_shared_error_and_status(
    client: TestClient, extract_document: Mock, status: int
) -> None:
    extract_document.side_effect = ExtractError("Safe message", status)
    response = client.post(PATH, headers={"Origin": ORIGIN})
    assert response.status_code == status
    assert '<span class="message-error">Safe message.</span>' in response.text
    assert "x-admin-fragment" in response.headers
    assert "hx-trigger" not in response.headers


def test_download_failure_hides_details(client: TestClient) -> None:
    with patch(
        "rag_backend.extract.db.get_document", return_value={"storagePath": "private-key.pdf"}
    ), patch(
        "rag_backend.extract.s3.download_pdf", side_effect=RuntimeError("private-bucket denied")
    ):
        response = client.post(PATH, headers={"Origin": ORIGIN})
    assert response.status_code == 502
    assert "Unable to download the document." in response.text
    assert "private" not in response.text


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"HX-Request": "true"},
        {"Origin": "null"},
        {"Origin": "https://evil.example"},
        {"Origin": "http://127.0.0.1:3000"},
        {"Origin": "http://evil.example:8000", "Host": "evil.example:8000"},
    ],
)
def test_refuses_cross_site_requests_before_any_work(
    client: TestClient, extract_document: Mock, headers: dict[str, str]
) -> None:
    response = client.post(PATH, headers=headers)
    assert response.status_code == 403
    extract_document.assert_not_called()
