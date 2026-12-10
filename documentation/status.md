# Current status

## Update: 2026-12-09

`app/api/extract/route.ts` writes embeddings. After it inserts chunk rows, it runs two updates for each vector: a string-built `UPDATE`, then a parameterized `UPDATE`. Both set `DocumentChunk.embedding`. Search and cited chat read that column. There is still no HNSW index, and chunk replacement plus the two writes are not one transaction.

This is a reading of the code and tests, not a new live check against Postgres or the model provider. The September note below that said embeddings were computed but not stored was wrong once those writes landed. It has been corrected.

Ingestion still has duplicate vector writes and nontransactional replacement. Hybrid search, managed tracing, reranking, and routing are planned. See [request timing](operations/request-timing.md), [streaming chat](operations/streaming-chat.md), and the [platform roadmap](architecture/platform-roadmap.md).

**Last verified against repository:** 2026-12-09 (extract route, retrieval SQL, and `prisma/migrations/20260809224012_add_chunk_embedding`).

This file changes often. Decisions belong in `adr/`; this file is "where we are right now."

## Milestone

Upload, extraction, chunking, embedding writes, vector search, and cited chat are implemented in the repository. The database column is `vector(1536)`. Search skips rows where `embedding` is null.

What is not done:

- The two embedding updates should become one parameterized write inside the same transaction as the chunk replacement.
- A live query should confirm `embedding IS NOT NULL` on a real document before adding an HNSW index.
- Authentication, orphaned S3 cleanup, and an evaluation set are still open.

## Open discrepancies between docs and repository

Found while restructuring documentation on 2026-09-01 — resolve by fixing the code, or by correcting the record if the description was simply wrong:

- **Filename sanitization.** The archived handoff describes filename sanitization as an implemented Phase 1 safeguard. The current `app/api/upload/route.ts` stores `uploadedFile.name` directly with no sanitization. Needs a decision either way.
- **S3 key prefix.** ADR-009 (and the archived log) describe a `documents/<uuid>.pdf`-style prefixed key. The current `lib/s3.ts` produces `<uuid>.<ext>` with no prefix. Functionally fine (still unique), but worth deciding deliberately if a prefix is wanted.
- **`container_name` in `compose.yaml`.** ADR-013 prefers letting Compose manage container names; `compose.yaml` sets `container_name: rag-postgres` explicitly. Not necessarily wrong, but an undecided deviation — see [ADR-013](adr/013-compose-managed-names-and-volumes.md).

## Known technical debt (tracked, not urgent)

- **Duplicate embedding writes.** Extraction updates each vector twice, and the first statement builds SQL from the vector text. Prefer the parameterized statement only, inside a transaction with the chunk replace.
- **Orphaned S3 objects.** If S3 upload succeeds but the Prisma insert fails, the S3 object is never cleaned up. No compensation/reconciliation step exists yet. See [ADR-008](adr/008-s3-upload-before-db-row.md).
- **Overly broad IAM policy.** The backend's IAM identity still uses `AmazonS3FullAccess` instead of a bucket-scoped custom policy. See [ADR-016](adr/016-iam-least-privilege-private-s3.md) and [operations/aws-and-s3.md](operations/aws-and-s3.md).

## Guardrails

- Do not switch away from PostgreSQL + pgvector unless there is a demonstrated scale requirement.
- Do not use a plain `postgres:17` Docker image; the active database image must include pgvector.
- Do not bypass or discard Prisma migration history.
- Do not use string-concatenated SQL for user-controlled values; parameterize raw SQL.
- Do not add a similarity index before confirming embeddings are actually stored in a live database.
- Do not treat "HTTP 200" as proof of success — verify persisted vectors and retrieval relevance in the database.
- Do not delete/recreate Docker volumes while debugging local infrastructure.

## Verification checklist

- [x] PDF upload to S3 works.
- [x] Document metadata persists in PostgreSQL.
- [x] PDF text downloads and extracts.
- [x] Semantic/token-aware chunking works.
- [x] Chunks persist and can be reprocessed idempotently.
- [x] Batch embedding generation works (19 chunks / 19 vectors / 1,536 dimensions verified against document ID 6).
- [x] pgvector extension is installed and enabled.
- [x] `DocumentChunk.embedding vector(1536)` is migrated.
- [x] The extract route writes embedding arrays onto `DocumentChunk.embedding`.
- [ ] A live row check confirms those arrays are non-null after this correction.
- [ ] HNSW similarity index exists.
- [x] Query endpoint returns nearest chunks in code (`POST /api/search`).
- [x] RAG answer endpoint returns cited answers in code (`POST /api/chat`).
- [ ] Retrieval relevance has been checked on a real corpus since chat shipped.
