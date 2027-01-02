import math
import os
import time
from unittest.mock import patch

import psycopg
import pytest
from fastapi.testclient import TestClient

from rag_backend import db
from rag_backend.main import app


def _axis(index: int, tilt: float = 0.0) -> list[float]:
    vector = [0.0] * 1536
    vector[index] = math.cos(tilt)
    vector[index + 1] = math.sin(tilt)
    return vector


def _chunks(*contents: str) -> list[dict]:
    return [
        {"content": content, "chunkIndex": index, "tokenCount": 1}
        for index, content in enumerate(contents)
    ]


def _unavailable(reason: str) -> None:
    if os.environ.get("CI"):
        pytest.fail(reason)
    pytest.skip(reason)


@pytest.fixture
def document_id():
    if not os.environ.get("DATABASE_URL"):
        _unavailable("DATABASE_URL is not set")
    try:
        if not db.pgvector_installed():
            _unavailable("pgvector is not installed")
    except psycopg.Error as error:
        _unavailable(f"database is unavailable: {error}")
    row = db.create_document(
        filename="pgvector-test.pdf",
        storage_path="pgvector-test.pdf",
        file_type="application/pdf",
        file_size=1,
    )
    yield row["id"]
    with db.connect() as conn:
        conn.execute('DELETE FROM "Document" WHERE id = %s', (row["id"],))


def _stored(document_id: int) -> list[str]:
    with db.connect() as conn:
        rows = conn.execute(
            '''
            SELECT content FROM "DocumentChunk"
            WHERE "documentId" = %s AND embedding IS NOT NULL
            ORDER BY "chunkIndex"
            ''',
            (document_id,),
        ).fetchall()
    return [row["content"] for row in rows]


def _status(document_id: int) -> str:
    return db.get_document(document_id)["status"]


def test_replaces_chunks_marks_processed_and_orders_by_distance(document_id: int) -> None:
    db.replace_document_chunks(
        document_id, _chunks("old"), lambda texts, timeout: [_axis(900)]
    )
    saved = db.replace_document_chunks(
        document_id,
        _chunks("near", "exact"),
        lambda texts, timeout: [_axis(700, 0.01), _axis(700)],
    )
    assert saved["kind"] == "success"
    assert saved["count"] == 2
    assert _stored(document_id) == ["near", "exact"]
    assert _status(document_id) == "processed"

    with db.connect() as conn:
        conn.execute(
            '''
            INSERT INTO "DocumentChunk" ("documentId", "chunkIndex", content, "tokenCount")
            VALUES (%s, 2, 'no vector', 1)
            ''',
            (document_id,),
        )
    results = db.search_chunks(_axis(700), 10)
    assert [row["content"] for row in results[:2]] == ["exact", "near"]
    assert results[0]["distance"] == pytest.approx(0, abs=1e-6)
    assert results[1]["distance"] == pytest.approx(1 - math.cos(0.01), abs=1e-6)
    assert "no vector" not in [row["content"] for row in results]
    assert len(db.search_chunks(_axis(700), 1)) == 1


def test_failed_vector_write_restores_previous_chunks(document_id: int) -> None:
    db.replace_document_chunks(
        document_id, _chunks("old"), lambda texts, timeout: [_axis(0)]
    )
    with db.connect() as conn:
        conn.execute(
            'UPDATE "Document" SET status = %s WHERE id = %s', ("uploaded", document_id)
        )
    with pytest.raises(psycopg.errors.DataException):
        db.replace_document_chunks(
            document_id,
            _chunks("new", "bad"),
            lambda texts, timeout: [_axis(0), [1.0, 2.0]],
        )
    assert _stored(document_id) == ["old"]
    assert _status(document_id) == "uploaded"


def test_failed_embeddings_keep_previous_chunks(document_id: int) -> None:
    db.replace_document_chunks(
        document_id, _chunks("old"), lambda texts, timeout: [_axis(0)]
    )
    failure = RuntimeError("provider failed")

    def fail(texts, timeout):
        raise failure

    saved = db.replace_document_chunks(document_id, _chunks("new"), fail)
    assert saved == {"kind": "embeddings_failed", "error": failure}
    assert _stored(document_id) == ["old"]


def test_busy_lock_skips_embeddings(document_id: int) -> None:
    calls = []
    with db.connect() as holder:
        holder.execute(
            "SELECT pg_advisory_xact_lock(%s, %s)",
            (db.EXTRACT_LOCK_NAMESPACE, document_id),
        )
        saved = db.replace_document_chunks(
            document_id, _chunks("new"), lambda texts, timeout: calls.append(texts)
        )
    assert saved == {"kind": "busy"}
    assert calls == []


def test_admin_extraction_is_refused_while_locked_then_succeeds(document_id: int) -> None:
    origin = "http://127.0.0.1:8000"
    client = TestClient(app, base_url=origin)

    def extract():
        return client.post(
            f"/admin/documents/{document_id}/extract", headers={"Origin": origin}
        )

    with patch("rag_backend.extract.s3.download_pdf", return_value=b"%PDF"), patch(
        "rag_backend.extract.extract_pdf_text", return_value="Refunds take 30 days."
    ), patch(
        "rag_backend.extract.embeddings.create_embeddings_in_batches",
        return_value=[_axis(0)],
    ) as embed:
        with db.connect() as holder:
            holder.execute(
                "SELECT pg_advisory_xact_lock(%s, %s)",
                (db.EXTRACT_LOCK_NAMESPACE, document_id),
            )
            busy = extract()
        assert busy.status_code == 409
        assert "Document extraction already in progress." in busy.text
        embed.assert_not_called()
        assert _stored(document_id) == []
        assert _status(document_id) == "uploaded"

        assert extract().status_code == 200
    assert _stored(document_id) == ["Refunds take 30 days."]
    assert _status(document_id) == "processed"


def test_admin_search_ranks_stored_passages_by_distance(document_id: int) -> None:
    db.replace_document_chunks(
        document_id,
        _chunks("near passage", "exact passage"),
        lambda texts, timeout: [_axis(500, 0.1), _axis(500)],
    )
    origin = "http://127.0.0.1:8000"
    with patch(
        "rag_backend.retrieval.embeddings.create_embeddings", return_value=[_axis(500)]
    ) as embed:
        response = TestClient(app, base_url=origin).post(
            "/admin/search", data={"question": " refunds "}, headers={"Origin": origin}
        )
    assert response.status_code == 200
    assert embed.call_args.args[0] == ["refunds"]
    expected = [
        "pgvector-test.pdf",
        f"Document {document_id}",
        "Chunk 1",
        "Distance 0.0000",
        "exact passage",
        "Chunk 0",
        "Distance 0.0050",
        "near passage",
    ]
    positions = [response.text.index(text) for text in expected]
    assert positions == sorted(positions)


def test_blocked_final_update_stops_at_the_transaction_limit(
    document_id: int, monkeypatch
) -> None:
    monkeypatch.setattr(db, "EXTRACT_TRANSACTION_TIMEOUT_MS", 1000)

    def slow_embed(texts, timeout):
        time.sleep(0.6)
        return [_axis(0)]

    with db.connect() as holder:
        holder.execute(
            'UPDATE "Document" SET status = status WHERE id = %s', (document_id,)
        )
        started = time.monotonic()
        with pytest.raises(psycopg.errors.QueryCanceled):
            db.replace_document_chunks(document_id, _chunks("new"), slow_embed)
        elapsed = time.monotonic() - started
    assert elapsed < 1.4
    assert _stored(document_id) == []
    assert _status(document_id) == "uploaded"


def test_expired_embedding_work_is_not_saved(document_id: int, monkeypatch) -> None:
    monkeypatch.setattr(db, "EXTRACT_TRANSACTION_TIMEOUT_MS", 200)

    def slow_embed(texts, timeout):
        time.sleep(0.3)
        return [_axis(0)]

    with pytest.raises((TimeoutError, psycopg.Error)):
        db.replace_document_chunks(document_id, _chunks("new"), slow_embed)
    assert _stored(document_id) == []
