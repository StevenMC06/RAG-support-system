# Python backend

This folder is the first slice of a Python port of the RAG support API. The existing Next.js app is unchanged and remains the production path. This service currently exposes the health check and reads the same PostgreSQL tables created by the Prisma migrations.

FastAPI is used because the rest of the API is a small set of JSON (and later SSE) HTTP routes. The current TypeScript handlers are thin request/response functions, and FastAPI maps that shape directly.

## Run locally

Prerequisites: Python 3.12, the Compose Postgres service, and applied Prisma migrations.

```bash
docker compose up -d postgres
npx prisma migrate deploy

cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

export DATABASE_URL=postgresql://rag_user:rag_password@localhost:5433/rag_support
uvicorn rag_backend.main:app --reload --port 8000
```

Health check:

```bash
curl -sS -o /tmp/health.json -w "%{http_code}\n" http://127.0.0.1:8000/api/health
```

`{"ok":true}` with HTTP 200 means the database accepted the query and the `vector` extension is installed. `{"ok":false}` with HTTP 503 means the extension is missing or the database check failed. The body does not include the database error.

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

These tests mock database access. They do not prove a live Postgres or pgvector path.

## Mapping to current TypeScript routes

| Current route | Python in this slice | Notes |
| --- | --- | --- |
| `GET /api/health` (`app/api/health/route.ts`) | `GET /api/health` | Same path, same `{ ok: true }` / `{ ok: false }` body, HTTP 503 when pgvector is missing or the database check fails. |
| Prisma `$queryRaw` health query | `rag_backend.db.pgvector_installed` | Same SQL: `SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') AS installed`. |
| `prisma.document.findMany` / `findUnique` | `list_documents`, `get_document` | Read-only helpers against `"Document"`. No HTTP list route yet. |
| `prisma.documentChunk` reads | `list_chunks` | Read-only helper against `"DocumentChunk"`. Embeddings are not selected in this slice. |

Upload, extract, search, chat, and the document list HTTP routes are not ported yet. See [PORT_PLAN.md](PORT_PLAN.md).

The Python service does not run Prisma migrations. Apply them with the existing `npx prisma migrate deploy` flow. Do not change the schema from this folder.
