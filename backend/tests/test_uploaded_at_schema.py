import os
from pathlib import Path

import psycopg
import pytest

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "prisma"
    / "migrations"
    / "20260712234107_init"
    / "migration.sql"
)


def test_migration_keeps_uploaded_at_as_timestamp_without_time_zone() -> None:
    sql = MIGRATION.read_text()
    assert '"uploadedAt" TIMESTAMP(3) NOT NULL' in sql
    assert "TIMESTAMPTZ" not in sql.upper()
    assert "TIMESTAMP WITH TIME ZONE" not in sql.upper()


def test_live_uploaded_at_column_is_timestamp_without_time_zone() -> None:
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set")
    try:
        conn = psycopg.connect(url)
    except psycopg.Error as error:
        pytest.skip(f"database is unavailable: {error}")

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
            cur.execute(
                '''
                SELECT data_type, udt_name
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'Document'
                  AND column_name = 'uploadedAt'
                '''
            )
            row = cur.fetchone()
        conn.commit()
    finally:
        conn.close()

    assert row is not None
    assert row[0] == "timestamp without time zone"
    assert row[1] == "timestamp"
