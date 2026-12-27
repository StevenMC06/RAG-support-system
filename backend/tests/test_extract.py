from unittest.mock import patch

from fastapi.testclient import TestClient


def test_accepts_json_body_with_utf8_bom(client: TestClient) -> None:
    with patch("rag_backend.extract.db.get_document", return_value=None):
        response = client.post(
            "/api/extract",
            content=b'\xef\xbb\xbf{"documentId": 1}',
            headers={"content-type": "application/json"},
        )
    assert response.status_code == 404
    assert response.json() == {"success": False, "message": "Document not found"}


def test_rejects_invalid_json(client: TestClient) -> None:
    response = client.post(
        "/api/extract",
        content=b"{",
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json() == {"success": False, "message": "Invalid request body"}


def test_rejects_non_object_body(client: TestClient) -> None:
    response = client.post("/api/extract", json="nope")
    assert response.status_code == 400
    assert response.json() == {"success": False, "message": "Invalid request body"}


def test_rejects_array_body_as_invalid_document_id(client: TestClient) -> None:
    response = client.post("/api/extract", json=["nope"])
    assert response.status_code == 400
    assert response.json() == {"success": False, "message": "Invalid document ID"}


def test_rejects_nan_and_infinity_as_invalid_json(client: TestClient) -> None:
    for body in (b'{"documentId": NaN}', b'{"documentId": Infinity}'):
        response = client.post(
            "/api/extract",
            content=body,
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 400
        assert response.json() == {"success": False, "message": "Invalid request body"}


def test_returns_500_for_out_of_range_document_id(client: TestClient) -> None:
    with patch("rag_backend.extract.db.get_document") as get_document:
        for document_id in (2147483648, 1e21):
            response = client.post("/api/extract", json={"documentId": document_id})
            assert response.status_code == 500
            assert response.json() == {
                "success": False,
                "message": "Unable to extract the document",
            }
    get_document.assert_not_called()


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


def test_returns_500_when_pdf_runtime_is_unavailable(client: TestClient) -> None:
    from rag_backend.pdf import PdfRuntimeError

    with patch(
        "rag_backend.extract.db.get_document",
        return_value={"id": 1, "storagePath": "file.pdf", "status": "uploaded"},
    ), patch(
        "rag_backend.extract.s3.download_pdf",
        return_value=b"%PDF",
    ), patch(
        "rag_backend.extract.extract_pdf_text",
        side_effect=PdfRuntimeError("node missing"),
    ):
        response = client.post("/api/extract", json={"documentId": 1})
    assert response.status_code == 500
    assert response.json() == {
        "success": False,
        "message": "Unable to extract the document",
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


def _extract_ready_patches():
    return (
        patch(
            "rag_backend.extract.db.get_document",
            return_value={"id": 1, "storagePath": "file.pdf", "status": "uploaded"},
        ),
        patch("rag_backend.extract.s3.download_pdf", return_value=b"%PDF"),
        patch(
            "rag_backend.extract.extract_pdf_text",
            return_value="Refunds are available within 30 days.",
        ),
    )


def test_returns_409_when_extract_lock_is_busy(client: TestClient) -> None:
    get_document, download_pdf, extract_pdf_text = _extract_ready_patches()
    with get_document, download_pdf, extract_pdf_text, patch(
        "rag_backend.extract.db.replace_document_chunks",
        return_value={"kind": "busy"},
    ), patch("rag_backend.extract.embeddings.create_embeddings_in_batches") as embed:
        response = client.post("/api/extract", json={"documentId": 1})
    assert response.status_code == 409
    assert response.json() == {
        "success": False,
        "message": "Document extraction already in progress",
    }
    embed.assert_not_called()


def test_returns_502_when_embeddings_fail(client: TestClient, caplog) -> None:
    get_document, download_pdf, extract_pdf_text = _extract_ready_patches()
    with get_document, download_pdf, extract_pdf_text, patch(
        "rag_backend.extract.db.replace_document_chunks",
        return_value={
            "kind": "embeddings_failed",
            "error": RuntimeError("provider rejected the key"),
        },
    ):
        response = client.post("/api/extract", json={"documentId": 1})
    assert response.status_code == 502
    assert response.json() == {
        "success": False,
        "message": "Unable to create embeddings",
    }
    assert "Embedding creation failed: provider rejected the key" in caplog.text


def test_returns_500_when_saving_chunks_fails(client: TestClient) -> None:
    get_document, download_pdf, extract_pdf_text = _extract_ready_patches()
    with get_document, download_pdf, extract_pdf_text, patch(
        "rag_backend.extract.db.replace_document_chunks",
        side_effect=RuntimeError("write failed"),
    ):
        response = client.post("/api/extract", json={"documentId": 1})
    assert response.status_code == 500
    assert response.json() == {
        "success": False,
        "message": "Unable to extract the document",
    }


def test_successful_extract_returns_chunk_and_embedding_counts(
    client: TestClient,
) -> None:
    get_document, download_pdf, extract_pdf_text = _extract_ready_patches()
    with get_document, download_pdf, extract_pdf_text, patch(
        "rag_backend.extract.db.replace_document_chunks",
        return_value={
            "kind": "success",
            "count": 1,
            "embeddings": [[0.1, 0.2]],
        },
    ) as replace:
        response = client.post("/api/extract", json={"documentId": 1})
    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "documentId": 1,
        "chunkCount": 1,
        "embeddingCount": 1,
        "embeddingDimensions": 2,
        "updatedEmbeddings": 1,
    }
    replace.assert_called_once()
