from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from rag_backend.admin import format_file_size


def _document(**fields) -> dict:
    return {
        "id": 1,
        "filename": "guide.pdf",
        "storagePath": "private-storage-key.pdf",
        "fileType": "application/pdf",
        "fileSize": 2048,
        "status": "uploaded",
        "uploadedAt": datetime(2026, 12, 6, 9, 5, 1, 234000),
        **fields,
    }


def _fragment(client: TestClient, documents: list[dict]) -> str:
    with patch("rag_backend.upload.db.list_documents", return_value=documents):
        response = client.get("/admin/documents")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    return response.text


def test_page_loads_without_reading_documents(client: TestClient) -> None:
    with patch("rag_backend.upload.db.list_documents") as list_documents:
        response = client.get("/admin")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert 'hx-get="/admin/documents" hx-trigger="load, documents-changed from:body"' in response.text
    assert "Loading documents" in response.text
    list_documents.assert_not_called()


@pytest.mark.parametrize(
    ("name", "content_type"),
    [
        ("admin.css", "text/css"),
        ("admin.js", "javascript"),
        ("answers.js", "javascript"),
        ("htmx.min.js", "javascript"),
    ],
)
def test_page_assets_are_served_locally(
    client: TestClient, name: str, content_type: str
) -> None:
    path = f"/admin/static/{name}"
    page = client.get("/admin").text
    assert path in page
    assert "https://" not in page
    response = client.get(path)
    assert response.status_code == 200
    assert content_type in response.headers["content-type"]


def test_lists_documents_in_the_order_returned(client: TestClient) -> None:
    html = _fragment(
        client,
        [
            _document(id=8, filename="newer.pdf", status="processed", fileSize=3 * 1024**2),
            _document(id=7, filename="older.pdf"),
        ],
    )
    assert html.index("newer.pdf") < html.index("older.pdf")
    assert "2 documents, newest first" in html
    assert "3.0 MB" in html
    assert "2.0 KB" in html
    assert '<time datetime="2026-12-06T09:05:01.234Z">2026-12-06 09:05</time>' in html
    assert '<span class="status status-success">processed</span>' in html
    assert '<span class="status status-pending">uploaded</span>' in html


def test_unknown_status_uses_the_neutral_color(client: TestClient) -> None:
    html = _fragment(client, [_document(status="archived")])
    assert '<span class="status status-neutral">archived</span>' in html
    assert "1 document, newest first" in html


def test_says_when_the_list_is_capped(client: TestClient) -> None:
    html = _fragment(client, [_document(id=number) for number in range(100)])
    assert "Showing the newest 100 documents" in html


def test_empty_list_has_its_own_message(client: TestClient) -> None:
    html = _fragment(client, [])
    assert "No documents yet." in html
    assert "<table" not in html


def test_failure_offers_retry_without_details(client: TestClient) -> None:
    with patch(
        "rag_backend.upload.db.list_documents",
        side_effect=RuntimeError("private-host refused"),
    ):
        response = client.get("/admin/documents")
    assert response.status_code == 500
    assert "Could not load documents." in response.text
    assert "Retry" in response.text
    assert "private-host" not in response.text


def test_escapes_stored_text_and_hides_storage_keys(client: TestClient) -> None:
    html = _fragment(
        client,
        [_document(filename="<img src=x onerror=alert(1)>.pdf", status="<b>odd</b>")],
    )
    assert "<img" not in html
    assert "<b>odd" not in html
    assert "&lt;img src=x onerror=alert(1)&gt;.pdf" in html
    assert "private-storage-key" not in html


@pytest.mark.parametrize(
    ("size", "label"),
    [
        (0, "0 B"),
        (1023, "1023 B"),
        (1024, "1.0 KB"),
        (1024**2 - 1, "1.0 MB"),
        (10 * 1024**2, "10.0 MB"),
    ],
)
def test_formats_file_sizes(size: int, label: str) -> None:
    assert format_file_size(size) == label
