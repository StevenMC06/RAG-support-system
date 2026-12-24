from io import BytesIO
from unittest.mock import patch

from fastapi.testclient import TestClient


def _pdf(name: str = "guide.pdf", content: bytes = b"pdf content", content_type: str = "application/pdf"):
    return {"document": (name, BytesIO(content), content_type)}


def test_returns_400_when_body_is_not_form_data(client: TestClient) -> None:
    response = client.post("/api/upload", json={})

    assert response.status_code == 400
    assert response.json() == {"success": False, "error": "Invalid request body"}


def test_returns_400_when_multipart_body_is_malformed(client: TestClient) -> None:
    response = client.post(
        "/api/upload",
        content=b"this is not multipart",
        headers={"content-type": "multipart/form-data; boundary=----bad"},
    )

    assert response.status_code == 400
    assert response.json() == {"success": False, "error": "Invalid request body"}


def test_rejects_urlencoded_body_without_a_file(client: TestClient) -> None:
    response = client.post("/api/upload", data={"document": "not-a-file"})

    assert response.status_code == 400
    assert response.json() == {"success": False, "error": "No valid file uploaded"}


def test_rejects_missing_file(client: TestClient) -> None:
    with patch("rag_backend.upload.s3.upload_pdf") as upload_pdf, patch(
        "rag_backend.upload.db.create_document"
    ) as create_document:
        response = client.post("/api/upload", files={"other": ("guide.pdf", BytesIO(b"pdf"), "application/pdf")})

    assert response.status_code == 400
    assert response.json() == {"success": False, "error": "No valid file uploaded"}
    upload_pdf.assert_not_called()
    create_document.assert_not_called()


def test_rejects_non_pdf_files(client: TestClient) -> None:
    response = client.post(
        "/api/upload",
        files={"document": ("note.txt", BytesIO(b"hello"), "text/plain")},
    )

    assert response.status_code == 400
    assert response.json() == {"success": False, "error": "Only PDF files are allowed"}


def test_rejects_pdf_larger_than_10_mb(client: TestClient) -> None:
    content = b"a" * (10 * 1024 * 1024 + 1)
    with patch("rag_backend.upload.s3.upload_pdf") as upload_pdf, patch(
        "rag_backend.upload.db.create_document"
    ) as create_document:
        response = client.post("/api/upload", files=_pdf("big.pdf", content))

    assert response.status_code == 400
    assert response.json() == {"success": False, "error": "Exceeds max size"}
    upload_pdf.assert_not_called()
    create_document.assert_not_called()


def test_accepts_pdf_of_exactly_10_mb(client: TestClient) -> None:
    content = b"a" * (10 * 1024 * 1024)
    document = {"id": 4, "filename": "exact.pdf"}
    with patch("rag_backend.upload.s3.upload_pdf", return_value="uuid.pdf") as upload_pdf, patch(
        "rag_backend.upload.db.create_document", return_value=document
    ):
        response = client.post("/api/upload", files=_pdf("exact.pdf", content))

    assert response.status_code == 200
    upload_pdf.assert_called_once()
    assert response.json() == {"success": True, "document": document}


def test_uploads_valid_pdf_and_persists_metadata(client: TestClient) -> None:
    document = {
        "id": 9,
        "filename": "guide.pdf",
        "storagePath": "11111111-1111-1111-1111-111111111111.pdf",
        "fileType": "application/pdf",
        "fileSize": 11,
        "status": "uploaded",
    }
    with patch(
        "rag_backend.upload.s3.upload_pdf",
        return_value="11111111-1111-1111-1111-111111111111.pdf",
    ) as upload_pdf, patch(
        "rag_backend.upload.db.create_document", return_value=document
    ) as create_document:
        response = client.post("/api/upload", files=_pdf())

    assert response.status_code == 200
    upload_pdf.assert_called_once_with(b"pdf content", "application/pdf")
    create_document.assert_called_once_with(
        filename="guide.pdf",
        storage_path="11111111-1111-1111-1111-111111111111.pdf",
        file_type="application/pdf",
        file_size=11,
    )
    assert response.json() == {"success": True, "document": document}


def test_sanitizes_stored_filename_without_changing_upload_name(client: TestClient) -> None:
    original = "..\\..\\secret/guide.pdf"
    with patch("rag_backend.upload.s3.upload_pdf", return_value="uuid.pdf"), patch(
        "rag_backend.upload.db.create_document",
        return_value={"id": 3, "filename": "....secretguide.pdf"},
    ) as create_document:
        response = client.post("/api/upload", files=_pdf(original))

    assert response.status_code == 200
    create_document.assert_called_once()
    assert create_document.call_args.kwargs["filename"] == "....secretguide.pdf"
    assert create_document.call_args.kwargs["storage_path"] == "uuid.pdf"


def test_returns_safe_error_when_storage_fails(client: TestClient) -> None:
    with patch(
        "rag_backend.upload.s3.upload_pdf",
        side_effect=RuntimeError("S3 unavailable"),
    ), patch("rag_backend.upload.db.create_document") as create_document:
        response = client.post("/api/upload", files=_pdf())

    assert response.status_code == 500
    assert response.json() == {
        "success": False,
        "error": "Unable to store the uploaded file",
    }
    assert "S3 unavailable" not in response.text
    create_document.assert_not_called()
