import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import psycopg
import pytest

from rag_backend import db

SESSION_TIMEZONE = "America/Los_Angeles"


def _connect():
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set")
    try:
        return psycopg.connect(url)
    except psycopg.Error as error:
        pytest.skip(f"database is unavailable: {error}")


def test_create_document_stores_uploaded_at_in_utc_with_non_utc_session(
    monkeypatch,
) -> None:
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'Document'
                '''
            )
            if cur.fetchone() is None:
                pytest.fail("Document table is missing; apply Prisma migrations first")
    finally:
        conn.close()

    monkeypatch.setenv("PGTZ", SESSION_TIMEZONE)
    document_id = None
    try:
        with db.connect() as check:
            with check.cursor() as cur:
                cur.execute("SHOW TIME ZONE")
                zone = cur.fetchone()
        assert zone is not None
        assert zone["TimeZone"] == SESSION_TIMEZONE

        utc_before = datetime.now(timezone.utc).replace(tzinfo=None)
        row = db.create_document(
            filename="guide.pdf",
            storage_path="uuid.pdf",
            file_type="application/pdf",
            file_size=11,
        )
        document_id = row["id"]
        utc_after = datetime.now(timezone.utc).replace(tzinfo=None)

        stored = row["uploadedAt"]
        if getattr(stored, "tzinfo", None) is not None:
            stored = stored.astimezone(timezone.utc).replace(tzinfo=None)

        assert utc_before - timedelta(seconds=2) <= stored <= utc_after + timedelta(seconds=2)

        local_now = datetime.now(timezone.utc).astimezone(ZoneInfo(SESSION_TIMEZONE)).replace(
            tzinfo=None
        )
        assert abs((stored - local_now).total_seconds()) > 60
    finally:
        if document_id is not None:
            with db.connect() as cleanup:
                cleanup.execute(
                    'DELETE FROM "Document" WHERE id = %s', (document_id,)
                )
