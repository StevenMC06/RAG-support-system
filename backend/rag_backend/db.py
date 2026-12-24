"""PostgreSQL access for the existing Prisma schema.

Tables and columns match prisma/migrations. This module does not create or
alter schema.
"""

from __future__ import annotations

import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row

PGVECTOR_CHECK_SQL = (
    "SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') AS installed"
)

# Prisma's documented PostgreSQL connect_timeout default is 5 seconds.
HEALTH_CONNECT_TIMEOUT_SECONDS = 5
HEALTH_STATEMENT_TIMEOUT_MS = 5000

DOCUMENT_COLUMNS = (
    'id, filename, "storagePath", "fileType", "fileSize", status, "uploadedAt"'
)

CHUNK_COLUMNS = (
    'id, "documentId", "chunkIndex", content, "tokenCount", "createdAt"'
)


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    return url


@contextmanager
def connect(
    *,
    connect_timeout: int | None = None,
    statement_timeout_ms: int | None = None,
) -> Iterator[psycopg.Connection[Any]]:
    kwargs: dict[str, Any] = {"row_factory": dict_row}
    if connect_timeout is not None:
        kwargs["connect_timeout"] = connect_timeout
    with psycopg.connect(database_url(), **kwargs) as conn:
        if statement_timeout_ms is not None:
            conn.execute(
                "SELECT set_config('statement_timeout', %s, false)",
                (str(int(statement_timeout_ms)),),
            )
        yield conn


def pgvector_installed() -> bool:
    """Return whether the vector extension is installed.

    Raises on connection or query failure so the health route can map that
    to HTTP 503, matching the TypeScript handler.
    """
    with connect(
        connect_timeout=HEALTH_CONNECT_TIMEOUT_SECONDS,
        statement_timeout_ms=HEALTH_STATEMENT_TIMEOUT_MS,
    ) as conn:
        with conn.cursor() as cur:
            cur.execute(PGVECTOR_CHECK_SQL)
            row = cur.fetchone()
    return bool(row and row.get("installed"))


def list_documents(limit: int = 100) -> list[dict[str, Any]]:
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f'''
                SELECT {DOCUMENT_COLUMNS}
                FROM "Document"
                ORDER BY "uploadedAt" DESC
                LIMIT %s
                ''',
                (limit,),
            )
            return list(cur.fetchall())


def get_document(document_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f'''
                SELECT {DOCUMENT_COLUMNS}
                FROM "Document"
                WHERE id = %s
                ''',
                (document_id,),
            )
            return cur.fetchone()


def utc_now() -> datetime:
    """Naive UTC timestamp, matching Prisma Client's @default(now()) writes."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def create_document(
    *,
    filename: str,
    storage_path: str,
    file_type: str,
    file_size: int,
    status: str = "uploaded",
) -> dict[str, Any]:
    uploaded_at = utc_now()
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f'''
                INSERT INTO "Document"
                    (filename, "storagePath", "fileType", "fileSize", status, "uploadedAt")
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING {DOCUMENT_COLUMNS}
                ''',
                (filename, storage_path, file_type, file_size, status, uploaded_at),
            )
            row = cur.fetchone()
        conn.commit()
    if row is None:
        raise RuntimeError("Document insert returned no row")
    return row


EXTRACT_TRANSACTION_TIMEOUT_MS = 300000
EXTRACT_LOCK_NAMESPACE = 72841


def replace_document_chunks(
    document_id: int,
    chunks: list[dict[str, Any]],
    embed_chunks,
) -> dict[str, Any]:
    with connect() as conn:
        conn.execute(
            "SELECT set_config('statement_timeout', %s, true)",
            (str(EXTRACT_TRANSACTION_TIMEOUT_MS),),
        )
        conn.execute(
            "SELECT set_config('idle_in_transaction_session_timeout', %s, true)",
            (str(EXTRACT_TRANSACTION_TIMEOUT_MS),),
        )
        deadline = time.monotonic() + (EXTRACT_TRANSACTION_TIMEOUT_MS / 1000)

        def embed_before_deadline(texts):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("extract transaction timed out")
            return embed_chunks(texts, timeout=remaining)

        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_try_advisory_xact_lock(%s, %s) AS acquired",
                (EXTRACT_LOCK_NAMESPACE, document_id),
            )
            lock = cur.fetchone()
            if not lock or not lock.get("acquired"):
                conn.rollback()
                return {"kind": "busy"}

            try:
                embeddings = embed_before_deadline([chunk["content"] for chunk in chunks])
            except Exception:
                conn.rollback()
                return {"kind": "embeddings_failed"}

            if len(embeddings) != len(chunks):
                conn.rollback()
                return {"kind": "embeddings_failed"}

            cur.execute(
                'DELETE FROM "DocumentChunk" WHERE "documentId" = %s',
                (document_id,),
            )
            for chunk in chunks:
                cur.execute(
                    '''
                    INSERT INTO "DocumentChunk"
                        ("documentId", "chunkIndex", content, "tokenCount")
                    VALUES (%s, %s, %s, %s)
                    ''',
                    (
                        document_id,
                        chunk["chunkIndex"],
                        chunk["content"],
                        chunk["tokenCount"],
                    ),
                )

            written = 0
            for index, chunk in enumerate(chunks):
                vector = "[" + ",".join(str(value) for value in embeddings[index]) + "]"
                cur.execute(
                    '''
                    UPDATE "DocumentChunk"
                    SET embedding = %s::vector
                    WHERE "documentId" = %s
                      AND "chunkIndex" = %s
                    ''',
                    (vector, document_id, chunk["chunkIndex"]),
                )
                written += cur.rowcount

            if written != len(chunks):
                raise RuntimeError("Failed to save all embeddings")
            if time.monotonic() >= deadline:
                raise TimeoutError("extract transaction timed out")

            cur.execute(
                'UPDATE "Document" SET status = %s WHERE id = %s',
                ("processed", document_id),
            )
        conn.commit()
    return {"kind": "success", "count": written, "embeddings": embeddings}


def search_chunks(query_embedding: list[float], limit: int) -> list[dict[str, Any]]:
    vector = "[" + ",".join(str(value) for value in query_embedding) + "]"
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                '''
                SELECT
                    id,
                    "documentId",
                    "chunkIndex",
                    content,
                    (embedding <=> %s::vector)::float8 AS distance
                FROM "DocumentChunk"
                WHERE embedding IS NOT NULL
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                ''',
                (vector, vector, limit),
            )
            rows = list(cur.fetchall())
    for row in rows:
        distance = row["distance"]
        if distance is None or distance != distance:
            row["distance"] = None
        else:
            number = float(distance)
            row["distance"] = int(number) if number.is_integer() else number
    return rows


def list_chunks(document_id: int) -> list[dict[str, Any]]:
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f'''
                SELECT {CHUNK_COLUMNS}
                FROM "DocumentChunk"
                WHERE "documentId" = %s
                ORDER BY "chunkIndex" ASC
                ''',
                (document_id,),
            )
            return list(cur.fetchall())
