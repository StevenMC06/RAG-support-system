from io import BytesIO
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


def _pdf(name: str = "guide.pdf", content: bytes = b"pdf content", content_type: str = "application/pdf"):
    return {"document": (name, BytesIO(content), content_type)}


def test_lists_documents_newest_first(client: TestClient) -> None:
    documents = [
        {
            "id": 2,
            "filename": "b.pdf",
            "storagePath": "b.pdf",
            "fileType": "application/pdf",
            "fileSize": 4,
            "status": "processed",
            "uploadedAt": "2026-12-24T03:00:00.000Z",
        },
        {
            "id": 1,
            "filename": "a.pdf",
            "storagePath": "a.pdf",
            "fileType": "application/pdf",
            "fileSize": 4,
            "status": "uploaded",
            "uploadedAt": "2026-12-24T02:00:00.000Z",
        },
    ]
    with patch("rag_backend.upload.db.list_documents", return_value=documents) as list_documents:
        response = client.get("/api/upload")
    assert response.status_code == 200
    assert response.json() == {"success": True, "documents": documents}
    list_documents.assert_called_once_with(100)


def test_list_failure_returns_a_safe_error(client: TestClient) -> None:
    with patch(
        "rag_backend.upload.db.list_documents",
        side_effect=RuntimeError("database unavailable"),
    ):
        response = client.get("/api/upload")
    assert response.status_code == 500
    assert response.json() == {"success": False, "error": "Unable to list documents"}
    assert "database unavailable" not in response.text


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


def _raw_disposition_upload(client: TestClient, disposition: bytes):
    boundary = "----bound"
    body = (
        f"--{boundary}\r\n".encode()
        + b"Content-Disposition: form-data; "
        + disposition
        + b"\r\nContent-Type: application/pdf\r\n\r\npdf\r\n"
        + f"--{boundary}--\r\n".encode()
    )
    with patch("rag_backend.upload.s3.upload_pdf", return_value="uuid.pdf"), patch(
        "rag_backend.upload.db.create_document",
        side_effect=lambda **kwargs: {"id": 1, "filename": kwargs["filename"]},
    ) as create_document:
        response = client.post(
            "/api/upload",
            content=body,
            headers={"content-type": f"multipart/form-data; boundary={boundary}"},
        )
        stored = (
            create_document.call_args.kwargs["filename"]
            if create_document.call_args
            else None
        )
    return response, stored


def _raw_upload(client: TestClient, filename_header: str | bytes):
    boundary = "----bound"
    header = (
        filename_header
        if isinstance(filename_header, bytes)
        else filename_header.encode("utf-8")
    )
    body = (
        f"--{boundary}\r\n".encode()
        + b'Content-Disposition: form-data; name="document"; '
        + header
        + b"\r\nContent-Type: application/pdf\r\n\r\npdf\r\n"
        + f"--{boundary}--\r\n".encode()
    )
    with patch("rag_backend.upload.s3.upload_pdf", return_value="uuid.pdf"), patch(
        "rag_backend.upload.db.create_document",
        side_effect=lambda **kwargs: {"id": 1, "filename": kwargs["filename"]},
    ) as create_document:
        response = client.post(
            "/api/upload",
            content=body,
            headers={"content-type": f"multipart/form-data; boundary={boundary}"},
        )
        stored = (
            create_document.call_args.kwargs["filename"]
            if create_document.call_args
            else None
        )
    return response, stored


def test_decodes_percent_0a_in_filename_then_strips_the_newline(
    client: TestClient,
) -> None:
    response, stored = _raw_upload(client, 'filename="new%0Aline.pdf"')
    assert response.status_code == 200
    assert stored == "newline.pdf"


def test_decodes_percent_0d_in_filename_then_strips_the_return(
    client: TestClient,
) -> None:
    response, stored = _raw_upload(client, 'filename="new%0Dline.pdf"')
    assert response.status_code == 200
    assert stored == "newline.pdf"


def test_decodes_percent_22_in_filename(client: TestClient) -> None:
    response, stored = _raw_upload(client, 'filename="foo%22bar.pdf"')
    assert response.status_code == 200
    assert stored == 'foo"bar.pdf'


def test_rejects_raw_newline_in_filename_header(client: TestClient) -> None:
    response, stored = _raw_upload(client, 'filename="new\nline.pdf"')
    assert response.status_code == 400
    assert response.json() == {"success": False, "error": "Invalid request body"}
    assert stored is None


def test_stores_utf8_and_trims_bom_and_nbsp_filenames(client: TestClient) -> None:
    cases = [
        (b'filename="\xef\xbb\xbfbom.pdf"', "bom.pdf"),
        (b'filename="bom.pdf\xef\xbb\xbf"', "bom.pdf"),
        (b'filename="\xc2\xa0nbsp.pdf\xc2\xa0"', "nbsp.pdf"),
        ('filename="café.pdf"'.encode(), "café.pdf"),
    ]
    for disposition, expected in cases:
        response, stored = _raw_upload(client, disposition)
        assert response.status_code == 200
        assert stored == expected


def test_matches_node_filename_header_forms(client: TestClient) -> None:
    accepted = [
        (b"name=\"document\"; filename*=UTF-8''star.pdf", "star.pdf"),
        (b"name=\"document\"; filename=\"plain.pdf\"; filename*=UTF-8''star.pdf", "star.pdf"),
        (b"name=\"document\"; filename*=UTF-8''star.pdf; filename=\"plain.pdf\"", "star.pdf"),
        (b'name="document"; filename=plain.pdf', "plain.pdf"),
        (b"name=\"document\"; filename='sq.pdf'", "'sq.pdf'"),
        (b'name=document; filename="plain.pdf"', "plain.pdf"),
        (b'name="document"; filename="a;b.pdf"', "a;b.pdf"),
        (b'name="document"; filename= "sp.pdf"', "sp.pdf"),
        (b'name="document"; filename="plain.pdf"; foo=bar', "plain.pdf"),
        (b'name="document"; filename="caf\xe9.pdf"', "caf\ufffd.pdf"),
        (b'name="document"; filename="\xa0nbsp.pdf"', "\ufffdnbsp.pdf"),
    ]
    for disposition, expected in accepted:
        response, stored = _raw_disposition_upload(client, disposition)
        assert response.status_code == 200
        assert stored == expected

    response, stored = _raw_disposition_upload(
        client,
        b'name="document"; filename ="sp.pdf"',
    )
    assert response.status_code == 400
    assert response.json() == {"success": False, "error": "Invalid request body"}
    assert stored is None


def test_keeps_literal_percent_encodings_that_node_does_not_decode(
    client: TestClient,
) -> None:
    cases = [
        ('filename="new%0aline.pdf"', "newline.pdf"),
        ('filename="a%41.pdf"', "a%41.pdf"),
        ('filename="dir%2Fguide.pdf"', "dir%2Fguide.pdf"),
        ('filename="new\tline.pdf"', "newline.pdf"),
    ]
    for disposition, expected in cases:
        response, stored = _raw_upload(client, disposition)
        assert response.status_code == 200
        assert stored == expected


def test_rejects_raw_cr_and_crlf_in_filename_header(client: TestClient) -> None:
    for disposition in ('filename="new\rline.pdf"', 'filename="new\r\nline.pdf"'):
        response, stored = _raw_upload(client, disposition)
        assert response.status_code == 400
        assert response.json() == {"success": False, "error": "Invalid request body"}
        assert stored is None


def test_rejects_escaped_quote_in_filename_header(client: TestClient) -> None:
    response, stored = _raw_upload(client, 'filename="foo\\"bar.pdf"')
    assert response.status_code == 400
    assert response.json() == {"success": False, "error": "Invalid request body"}
    assert stored is None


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


def test_uses_the_first_of_two_document_parts(client: TestClient) -> None:
    with patch(
        "rag_backend.upload.s3.upload_pdf", return_value="key.pdf"
    ) as upload_pdf, patch(
        "rag_backend.upload.db.create_document", side_effect=lambda **fields: fields
    ) as create_document:
        response = client.post(
            "/api/upload",
            files=[
                ("document", ("first.pdf", b"first", "application/pdf")),
                ("document", ("second.pdf", b"second file", "text/plain")),
            ],
        )
    assert response.status_code == 200
    upload_pdf.assert_called_once_with(b"first", "application/pdf")
    assert create_document.call_args.kwargs["filename"] == "first.pdf"
    assert create_document.call_args.kwargs["file_size"] == 5


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "null"},
        {"Origin": "https://evil.example"},
        {"Origin": "http://127.0.0.1:3000", "Host": "127.0.0.1:8000"},
        {"Origin": "http://evil.example:8000", "Host": "evil.example:8000"},
    ],
)
def test_refuses_cross_site_browser_uploads(
    client: TestClient, headers: dict[str, str]
) -> None:
    with patch("rag_backend.upload.receive_upload") as receive_upload:
        response = client.post("/api/upload", files=_pdf(), headers=headers)
    assert response.status_code == 403
    assert response.json() == {
        "success": False,
        "error": "Cross-site uploads are not allowed",
    }
    receive_upload.assert_not_called()


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "backend:8000"},
        {"Origin": "http://127.0.0.1:8000", "Host": "127.0.0.1:8000"},
    ],
    ids=["no-origin", "same-origin"],
)
def test_accepts_clients_without_an_origin_and_same_origin_pages(
    client: TestClient, headers: dict[str, str]
) -> None:
    with patch("rag_backend.upload.s3.upload_pdf", return_value="key.pdf"), patch(
        "rag_backend.upload.db.create_document", return_value={"id": 1}
    ):
        response = client.post("/api/upload", files=_pdf(), headers=headers)
    assert response.status_code == 200
