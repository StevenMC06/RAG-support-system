import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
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


def _database_name() -> str:
    path = urlsplit(os.environ["DATABASE_URL"]).path.lstrip("/")
    return path or "rag_support"


def _read_database_timezone(conn) -> str | None:
    with conn.cursor() as cur:
        cur.execute(
            '''
            SELECT cfg
            FROM pg_database d
            LEFT JOIN pg_db_role_setting s
              ON s.setdatabase = d.oid AND s.setrole = 0
            LEFT JOIN LATERAL unnest(COALESCE(s.setconfig, ARRAY[]::text[])) AS cfg
              ON cfg LIKE 'TimeZone=%%'
            WHERE d.datname = current_database()
            '''
        )
        row = cur.fetchone()
    if not row or row[0] is None:
        return None
    return row[0].split("=", 1)[1]


def _restore_database_timezone(database_name: str, original: str | None) -> None:
    reset = _connect()
    try:
        reset.autocommit = True
        with reset.cursor() as cur:
            if original is None:
                cur.execute(f"ALTER DATABASE {database_name} RESET timezone")
            else:
                cur.execute(
                    f"ALTER DATABASE {database_name} SET timezone TO '{original}'"
                )
    finally:
        reset.close()


def test_create_document_stores_uploaded_at_in_utc_with_non_utc_session() -> None:
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''
                CREATE TABLE IF NOT EXISTS "Document" (
                    "id" SERIAL NOT NULL,
                    "filename" TEXT NOT NULL,
                    "storagePath" TEXT NOT NULL,
                    "fileType" TEXT NOT NULL,
                    "fileSize" INTEGER NOT NULL,
                    "status" TEXT NOT NULL,
                    "uploadedAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    CONSTRAINT "Document_pkey" PRIMARY KEY ("id")
                )
                '''
            )
        conn.commit()
    finally:
        conn.close()

    database_name = _database_name()
    setup = _connect()
    try:
        setup.autocommit = True
        original_timezone = _read_database_timezone(setup)
        with setup.cursor() as cur:
            cur.execute(
                f"ALTER DATABASE {database_name} SET timezone TO '{SESSION_TIMEZONE}'"
            )
    finally:
        setup.close()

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
        _restore_database_timezone(database_name, original_timezone)
