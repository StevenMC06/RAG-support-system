from unittest.mock import patch

from fastapi.testclient import TestClient


def test_rejects_invalid_json(client: TestClient) -> None:
    response = client.post(
        "/api/extract",
        content=b"{",
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json() == {"success": False, "message": "Invalid request body"}


def test_rejects_non_object_body(client: TestClient) -> None:
    response = client.post("/api/extract", json=["nope"])
    assert response.status_code == 400
    assert response.json() == {"success": False, "message": "Invalid request body"}


def test_rejects_fractional_document_id(client: TestClient) -> None:
    with patch("rag_backend.extract.db.get_document") as get_document:
        response = client.post("/api/extract", json={"documentId": 1.5})
    assert response.status_code == 400
    assert response.json() == {"success": False, "message": "Invalid document ID"}
    get_document.assert_not_called()


def test_returns_500_when_lookup_fails(client: TestClient) -> None:
    with patch(
        "rag_backend.extract.db.get_document",
        side_effect=RuntimeError("db down"),
    ):
        response = client.post("/api/extract", json={"documentId": 1})
    assert response.status_code == 500
    assert response.json() == {
        "success": False,
        "message": "Unable to extract the document",
    }


def test_returns_404_when_document_is_missing(client: TestClient) -> None:
    with patch("rag_backend.extract.db.get_document", return_value=None):
        response = client.post("/api/extract", json={"documentId": 9})
    assert response.status_code == 404
    assert response.json() == {"success": False, "message": "Document not found"}


def test_returns_502_when_s3_download_fails(client: TestClient) -> None:
    with patch(
        "rag_backend.extract.db.get_document",
        return_value={"id": 1, "storagePath": "file.pdf", "status": "uploaded"},
    ), patch(
        "rag_backend.extract.s3.download_pdf",
        side_effect=RuntimeError("missing"),
    ):
        response = client.post("/api/extract", json={"documentId": 1})
    assert response.status_code == 502
    assert response.json() == {
        "success": False,
        "message": "Unable to download the document",
    }


def test_returns_422_when_pdf_text_extraction_fails(client: TestClient) -> None:
    with patch(
        "rag_backend.extract.db.get_document",
        return_value={"id": 1, "storagePath": "file.pdf", "status": "uploaded"},
    ), patch(
        "rag_backend.extract.s3.download_pdf",
        return_value=b"invalid",
    ), patch(
        "rag_backend.extract.extract_pdf_text",
        side_effect=RuntimeError("corrupt PDF"),
    ):
        response = client.post("/api/extract", json={"documentId": 1})
    assert response.status_code == 422
    assert response.json() == {
        "success": False,
        "message": "Unable to read text from the PDF",
    }


def test_returns_422_when_pdf_has_no_text(client: TestClient) -> None:
    with patch(
        "rag_backend.extract.db.get_document",
        return_value={"id": 1, "storagePath": "file.pdf", "status": "uploaded"},
    ), patch(
        "rag_backend.extract.s3.download_pdf",
        return_value=b"%PDF",
    ), patch(
        "rag_backend.extract.extract_pdf_text",
        return_value="   ",
    ):
        response = client.post("/api/extract", json={"documentId": 1})
    assert response.status_code == 422
    assert response.json() == {
        "success": False,
        "message": "The PDF did not contain any text",
    }


def test_does_not_mark_processed_before_embeddings(client: TestClient) -> None:
    document = {"id": 1, "storagePath": "file.pdf", "status": "uploaded"}
    with patch(
        "rag_backend.extract.db.get_document",
        return_value=document,
    ), patch(
        "rag_backend.extract.s3.download_pdf",
        return_value=b"%PDF",
    ), patch(
        "rag_backend.extract.extract_pdf_text",
        return_value="Refunds are available within 30 days.",
    ):
        response = client.post("/api/extract", json={"documentId": 1})
    assert document["status"] == "uploaded"
    assert response.status_code == 500
    assert response.json() == {
        "success": False,
        "message": "Unable to extract the document",
    }
