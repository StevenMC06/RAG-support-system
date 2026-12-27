from io import BytesIO
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from rag_backend.main import app
from rag_backend.upload import MAX_FILE_SIZE

ORIGIN = "http://127.0.0.1:8000"


@pytest.fixture
def client() -> TestClient:
    return TestClient(app, base_url=ORIGIN)


@pytest.fixture
def upload_pdf():
    with patch("rag_backend.upload.s3.upload_pdf", return_value="private-key.pdf") as mock:
        yield mock


@pytest.fixture
def create_document():
    with patch(
        "rag_backend.upload.db.create_document",
        side_effect=lambda **fields: {"id": 1, "filename": fields["filename"]},
    ) as mock:
        yield mock


def _upload(
    client: TestClient,
    name: str = "guide.pdf",
    content: bytes = b"pdf",
    content_type: str = "application/pdf",
    headers: dict[str, str] | None = None,
):
    return client.post(
        "/admin/documents",
        files={"document": (name, BytesIO(content), content_type)},
        headers={"Origin": ORIGIN} if headers is None else headers,
    )


def test_page_offers_upload_with_the_server_size_limit(client: TestClient) -> None:
    html = client.get("/admin").text
    assert 'hx-post="/admin/documents"' in html
    assert f'data-max-bytes="{MAX_FILE_SIZE}"' in html
    assert "PDF, up to 10 MB" in html


def test_stores_the_pdf_and_asks_the_list_to_refresh(
    client: TestClient, upload_pdf: Mock, create_document: Mock
) -> None:
    response = _upload(client)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["hx-trigger"] == "documents-changed"
    assert response.headers["cache-control"] == "no-store"
    assert "Uploaded guide.pdf" in response.text
    assert "private-key" not in response.text
    upload_pdf.assert_called_once_with(b"pdf", "application/pdf")
    create_document.assert_called_once_with(
        filename="guide.pdf",
        storage_path="private-key.pdf",
        file_type="application/pdf",
        file_size=3,
    )


def test_escapes_the_filename(
    client: TestClient, upload_pdf: Mock, create_document: Mock
) -> None:
    response = _upload(client, name="<img src=x onerror=alert(1)>.pdf")
    assert response.status_code == 200
    assert "<img" not in response.text
    assert "&lt;img src=x onerror=alert(1)&gt;.pdf" in response.text


@pytest.mark.parametrize(
    ("upload", "message"),
    [
        ({"name": "note.txt", "content_type": "text/plain"}, "Only PDF files are allowed."),
        ({"content": b"a" * (MAX_FILE_SIZE + 1)}, "Exceeds max size."),
    ],
    ids=["wrong-type", "too-large"],
)
def test_refuses_invalid_files(
    client: TestClient,
    upload_pdf: Mock,
    create_document: Mock,
    upload: dict,
    message: str,
) -> None:
    response = _upload(client, **upload)
    assert response.status_code == 400
    assert message in response.text
    assert "x-admin-fragment" in response.headers
    assert "hx-trigger" not in response.headers
    upload_pdf.assert_not_called()
    create_document.assert_not_called()


def test_refuses_a_missing_file(client: TestClient, upload_pdf: Mock) -> None:
    response = client.post(
        "/admin/documents", data={"other": "value"}, headers={"Origin": ORIGIN}
    )
    assert response.status_code == 400
    assert "No valid file uploaded." in response.text
    upload_pdf.assert_not_called()


def test_storage_failure_hides_details(
    client: TestClient, upload_pdf: Mock, create_document: Mock
) -> None:
    upload_pdf.side_effect = RuntimeError("private-bucket denied")
    response = _upload(client)
    assert response.status_code == 500
    assert "Unable to store the uploaded file." in response.text
    assert "private-bucket" not in response.text
    assert "hx-trigger" not in response.headers
    create_document.assert_not_called()


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"HX-Request": "true"},
        {"Origin": "null"},
        {"Origin": "https://evil.example"},
        {"Origin": "http://127.0.0.1:3000"},
        {"Origin": "http://localhost:8000"},
        {"Origin": "https://127.0.0.1:8000"},
        {"Origin": "http://127.0.0.1:8000.evil.example"},
        {"Origin": "http://evil.example:8000", "Host": "evil.example:8000"},
        {"Origin": "http://localhost.evil.example", "Host": "localhost.evil.example"},
        {"Origin": "http://[", "Host": "["},
    ],
)
def test_refuses_cross_site_uploads_before_reading_the_body(
    client: TestClient, headers: dict[str, str]
) -> None:
    with patch("rag_backend.admin.receive_upload") as receive_upload:
        response = _upload(client, headers=headers)
    assert response.status_code == 403
    receive_upload.assert_not_called()


@pytest.mark.parametrize(
    "host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000", "localhost"]
)
def test_accepts_every_local_address(
    client: TestClient, upload_pdf: Mock, create_document: Mock, host: str
) -> None:
    response = _upload(client, headers={"Host": host, "Origin": f"http://{host}"})
    assert response.status_code == 200
    upload_pdf.assert_called_once()
