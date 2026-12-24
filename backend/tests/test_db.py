from unittest.mock import MagicMock, patch

import pytest

from rag_backend import db


def _connection_with_row(row):
    cursor = MagicMock()
    cursor.fetchone.return_value = row
    cursor.fetchall.return_value = [] if row is None else [row]
    cursor.__enter__.return_value = cursor
    cursor.__exit__.return_value = False

    conn = MagicMock()
    conn.cursor.return_value = cursor
    conn.__enter__.return_value = conn
    conn.__exit__.return_value = False
    return conn, cursor


def test_pgvector_installed_reads_extension_catalog() -> None:
    conn, cursor = _connection_with_row({"installed": True})

    with patch("rag_backend.db.connect", return_value=conn) as connect:
        assert db.pgvector_installed() is True

    connect.assert_called_once_with(
        connect_timeout=db.HEALTH_CONNECT_TIMEOUT_SECONDS,
        statement_timeout_ms=db.HEALTH_STATEMENT_TIMEOUT_MS,
    )
    cursor.execute.assert_called_once_with(db.PGVECTOR_CHECK_SQL)


def test_pgvector_installed_is_false_when_extension_is_absent() -> None:
    conn, _cursor = _connection_with_row({"installed": False})

    with patch("rag_backend.db.connect", return_value=conn):
        assert db.pgvector_installed() is False


def test_database_url_requires_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL is not set"):
        db.database_url()


def test_list_documents_orders_newest_first_and_caps_at_100() -> None:
    conn, cursor = _connection_with_row({"id": 2, "filename": "b.pdf"})

    with patch("rag_backend.db.connect", return_value=conn):
        rows = db.list_documents()

    sql, params = cursor.execute.call_args[0]
    assert 'FROM "Document"' in sql
    assert 'ORDER BY "uploadedAt" DESC' in sql
    assert params == (100,)
    assert rows == [{"id": 2, "filename": "b.pdf"}]


def test_get_document_reads_by_id() -> None:
    conn, cursor = _connection_with_row({"id": 7, "filename": "guide.pdf"})

    with patch("rag_backend.db.connect", return_value=conn):
        row = db.get_document(7)

    sql, params = cursor.execute.call_args[0]
    assert 'FROM "Document"' in sql
    assert params == (7,)
    assert row == {"id": 7, "filename": "guide.pdf"}


def test_create_document_inserts_uploaded_row() -> None:
    conn, cursor = _connection_with_row(
        {
            "id": 9,
            "filename": "guide.pdf",
            "storagePath": "uuid.pdf",
            "fileType": "application/pdf",
            "fileSize": 11,
            "status": "uploaded",
        }
    )

    with patch("rag_backend.db.connect", return_value=conn):
        row = db.create_document(
            filename="guide.pdf",
            storage_path="uuid.pdf",
            file_type="application/pdf",
            file_size=11,
        )

    sql, params = cursor.execute.call_args[0]
    assert 'INSERT INTO "Document"' in sql
    assert '"uploadedAt"' in sql
    assert params[:5] == ("guide.pdf", "uuid.pdf", "application/pdf", 11, "uploaded")
    assert params[5].tzinfo is None
    conn.commit.assert_called_once()
    assert row["id"] == 9


def test_list_chunks_reads_document_chunks_in_index_order() -> None:
    conn, cursor = _connection_with_row(
        {"id": 1, "documentId": 7, "chunkIndex": 0, "content": "Policy"}
    )

    with patch("rag_backend.db.connect", return_value=conn):
        rows = db.list_chunks(7)

    sql, params = cursor.execute.call_args[0]
    assert 'FROM "DocumentChunk"' in sql
    assert 'ORDER BY "chunkIndex" ASC' in sql
    assert params == (7,)
    assert rows[0]["content"] == "Policy"
