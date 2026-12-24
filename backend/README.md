# Python backend

This folder is a Python port of the RAG support API. The existing Next.js app is unchanged and remains the production path. This service currently exposes health, PDF upload, PDF text extraction, chunking, search, and chat, and reads or writes the same PostgreSQL tables created by the Prisma migrations.

FastAPI is used because the rest of the API is a small set of JSON (and later SSE) HTTP routes. The current TypeScript handlers are thin request/response functions, and FastAPI maps that shape directly.

## Run locally

Prerequisites: Python 3.12, Node.js, the Compose Postgres service, and applied Prisma migrations. PDF text extraction runs the same `pdf-parse` engine as the TypeScript route.

```bash
docker compose up -d postgres
npx prisma migrate deploy

cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

export DATABASE_URL=postgresql://rag_user:rag_password@localhost:5433/rag_support
export AWS_REGION=your-aws-region
export AWS_BUCKET_NAME=your-development-bucket
# Omit the static keys to use the AWS default credential chain.
export AWS_ACCESS_KEY_ID=your-development-access-key
export AWS_SECRET_ACCESS_KEY=your-development-secret-key
export OPENAI_API_KEY=your-openai-api-key
uvicorn rag_backend.main:app --reload --port 8000
```

Health check:

```bash
curl -sS -o /tmp/health.json -w "%{http_code}\n" http://127.0.0.1:8000/api/health
```

`{"ok":true}` with HTTP 200 means the database accepted the query and the `vector` extension is installed. `{"ok":false}` with HTTP 503 means the extension is missing or the database check failed. The health check gives up after about 5 seconds if the database does not answer. The body does not include the database error.

Upload:

```bash
curl -X POST http://127.0.0.1:8000/api/upload -F 'document=@sample.pdf'
```

Optional Compose service (does not start with the default `docker compose up`):

```bash
docker compose --profile python up -d --build backend
```

Inside Compose the backend uses hostname `postgres` and port `5432`.

## Tests

```bash
cd backend
pytest
```

These tests mock database and S3 access. They do not prove a live Postgres, pgvector, or S3 path.

## Mapping to current TypeScript routes

| Current route | Python in this slice | Notes |
| --- | --- | --- |
| `GET /api/health` (`app/api/health/route.ts`) | `GET /api/health` | Same path, same `{ ok: true }` / `{ ok: false }` body, HTTP 503 when pgvector is missing or the database check fails. Connection and statement timeouts are about 5 seconds. |
| Prisma `$queryRaw` health query | `rag_backend.db.pgvector_installed` | Same SQL: `SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') AS installed`. |
| `POST /api/upload` (`app/api/upload/route.ts`) | `POST /api/upload` | Same multipart field, validation errors, 10 MB limit, sanitized stored filename, `<uuid>.pdf` S3 key, and `{ success: true, document }` body. |
| `lib/s3.ts` `uploadedToS3` | `rag_backend.s3.upload_pdf` | Explicit keys only when both `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` are set; otherwise the default credential chain. |
| `prisma.document.create` | `rag_backend.db.create_document` | Inserts into `"Document"` after the S3 upload. |
| `prisma.document.findMany` / `findUnique` | `list_documents`, `get_document` | Read helpers against `"Document"`. |
| `GET /api/upload` (`app/api/upload/route.ts`) | `GET /api/upload` | Newest first, capped at 100, `{ success: true, documents }`, and HTTP 500 `Unable to list documents` on failure. |
| `prisma.documentChunk` reads | `list_chunks` | Read-only helper against `"DocumentChunk"`. Embeddings are not selected yet. |
| `POST /api/extract` (`app/api/extract/route.ts`) | `POST /api/extract` | Same validation, 400/404/409/422/500/502 bodies, success body, embedding batches of 64, advisory lock, transactional replace, and `processed` status. |
| `lib/chunkTest.ts` | `rag_backend.chunking.chunk_text` | Same tokenizer, cleaning, sentence split, and overlap rules. |
| `lib/s3.ts` `downloadFromS3` | `rag_backend.s3.download_pdf` | Reads the stored object key from the configured bucket. |
| `lib/embeddings.ts` | `rag_backend.embeddings` | `text-embedding-3-small`, float encoding, batches of 64. |
| `POST /api/search` (`app/api/search/route.ts`) | `POST /api/search` | Same question validation, trimmed question, 5-result limit, cosine-distance ordering, and `{ success, question, results }` body. |
| `lib/retrieval.ts` `retrieveChunks` | `rag_backend.retrieval.retrieve_chunks` | Embeds the trimmed question, requires a finite 1536-dimension vector, and searches chunks with a non-null embedding. |
| `POST /api/chat` (`app/api/chat/route.ts`) | `POST /api/chat` | Same question validation, retrieval, `gpt-4.1-mini` prompt, JSON fallback, SSE events, and `X-Request-ID` header. |

PDF text is extracted with the same `pdf-parse` engine as the TypeScript route, including its default `-- n of m --` page markers. See [PORT_PLAN.md](PORT_PLAN.md).

The Python service does not run Prisma migrations. Apply them with the existing `npx prisma migrate deploy` flow. Do not change the schema from this folder.
