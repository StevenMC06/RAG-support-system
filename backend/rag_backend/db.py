"""PostgreSQL access for the existing Prisma schema.

Tables and columns match prisma/migrations. This module does not create or
alter schema.
"""

from __future__ import annotations

import os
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
