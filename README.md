# RAG Support System

A document-backed support prototype. It stores source PDFs, extracts and chunks their text, writes embeddings, and answers questions with citations from the retrieved passages.

**Status:** development prototype, for use on one machine. Upload, extraction, vector search, and cited streaming answers were checked once with real S3, PostgreSQL, and OpenAI on 2027-01-01. See the [migration review](documentation/plans/phase-10-migration-review.md).

The first version was a Next.js and TypeScript app. The Python service replaced it, and the old code is kept on the `lead/legacy-typescript` branch.

## Current capabilities

- Admin page at `/admin` for listing, uploading, extracting, searching, and asking questions.
- Accept PDFs up to 10 MB through `POST /api/upload`.
- Store source files in AWS S3 under unprefixed UUID-based keys such as `<uuid>.pdf` and metadata in PostgreSQL.
- Extract PDF text through `POST /api/extract`.
- Split text with the `cl100k_base` tokenizer: 500 target tokens, 600 maximum, and 75 overlap tokens.
- During extraction, create `text-embedding-3-small` embeddings and write them to `DocumentChunk.embedding` (`vector(1536)`).
- Return nearest chunks through `POST /api/search` (cosine distance, 5 results).
- Answer through `POST /api/chat` with `gpt-4.1-mini`, using only the retrieved chunks as context. Callers that send `Accept: text/event-stream` get a stream; others get JSON.
- Attach a request ID and stage timing to search and chat calls.

## Architecture

```mermaid
flowchart TD
  Client[Admin page or API client] --> Upload[Upload]
  Upload --> S3[(AWS S3)]
  Upload --> DB[(PostgreSQL + pgvector)]
  Client --> Extract[Extraction]
  S3 --> Extract
  Extract --> Parse[PDF parsing and token chunking]
  Parse --> Lock[Transaction: acquire document lock]
  Lock --> Embed[Generate embeddings in batches]
  Embed --> Replace[Replace chunks, write vectors, mark processed]
  Replace --> DB
  Client --> Search[Vector search]
  Client --> Chat[Chat]
  Chat --> Search
  Search --> DB
  Chat --> Model[Answer model]
```

FastAPI serves the admin page and the JSON API from the same Python functions. S3 holds original PDFs. PostgreSQL holds document metadata, chunks, and embeddings. Chat retrieves chunks before calling the model, and returns those chunks as citations. Citations identify retrieved passages; they are not a claim that every sentence is supported by every source.

| Path | Contents |
| --- | --- |
| `backend/rag_backend/` | The service: routes, admin page, storage, retrieval, and answers |
| `backend/extract_pdf.mjs` | Reads PDF text with `pdf-parse`, run by the service as a Node process |
| `prisma/` | Database schema and migrations |
| `documentation/` | Decisions, architecture, and operations |

See [backend/README.md](backend/README.md) for routes and behavior, and [system overview](documentation/architecture/system-overview.md) for diagrams.

## Run locally

Prerequisites: Node.js 24 with npm, Docker Compose, an AWS S3 bucket with permission to put and get objects, and an OpenAI API key. Use non-sensitive sample PDFs.

```bash
git clone https://github.com/StevenMC06/RAG-support-system.git
cd RAG-support-system
cp .env.example .env
```

Fill in `.env`. For an EC2 instance role or a local AWS profile, omit the static access keys so the AWS SDK can use its default credential provider chain. Docker containers do not see a local AWS profile. Never commit real AWS or OpenAI credentials. The database credentials match `compose.yaml` and are for local development only.

Create the database tables, then start the service:

```bash
npm ci
docker compose up -d --wait postgres
npx prisma migrate deploy
docker compose up -d --build backend
```

Open <http://127.0.0.1:8000/admin>. The database is published on host port 5433. Inside Compose the backend uses `postgres:5432`. To run the service without Docker, see [backend/README.md](backend/README.md#run-locally).

There is no login, so the service is published on `127.0.0.1` only. Do not expose it to a network.

## API smoke check

These commands use the real bucket and OpenAI.

```bash
curl -X POST http://127.0.0.1:8000/api/upload -F 'document=@sample.pdf'
curl -X POST http://127.0.0.1:8000/api/extract -H 'Content-Type: application/json' -d '{"documentId":1}'
curl -X POST http://127.0.0.1:8000/api/search -H 'Content-Type: application/json' -d '{"question":"What does the document say about refunds?"}'
curl -N -X POST http://127.0.0.1:8000/api/chat -H 'Content-Type: application/json' -H 'Accept: text/event-stream' -d '{"question":"What does the document say about refunds?"}'
```

Replace `1` with the ID returned by your upload. Extraction must finish before search or chat can retrieve that document. Streaming chat emits `sources`, `delta`, and `done` events.

## Validation

```bash
npm run lint
cd backend
pytest
pytest browser_tests
```

CI runs the same checks after applying the Prisma migrations to a fresh pgvector database (`.github/workflows/quality.yml`). The tests mock S3 and OpenAI, so they do not prove a live retrieval path. See [backend/README.md](backend/README.md#tests).

## Engineering decisions and limitations

- **UUID object keys** avoid filename collisions; they do not deduplicate retries.
- **Token-based chunking** makes chunk size explicit for embedding inputs. Chunk quality and overlap still need retrieval evaluation.
- **Extraction concurrency:** a transaction-scoped advisory lock rejects overlapping extracts for the same document with HTTP 409 before embeddings are requested. The database transaction remains open during embedding calls and has a five-minute timeout.
- **Embedding writes** happen inside extraction. Chunk deletion, insertion, and vector updates run in one database transaction, with one parameterized update per vector.
- **No similarity index yet.** Search orders by cosine distance (`<=>`) without an HNSW index. That is fine for a small local corpus and will not stay fine as the table grows.
- **Cross-service recovery:** S3 upload can succeed while metadata creation fails, leaving an orphaned object. Cleanup and idempotency are planned.
- **Processing status:** `uploaded` is set on upload; `processed` is set in the chunk replacement transaction after vectors are written. Failed extraction keeps the previous status. Search only returns chunks whose embedding is non-null.
- **Streaming:** Stop closes the connection and prevents answer generation from starting after a cancelled retrieval. Embedding and database work already running is not interrupted. Partial text stays on screen and is labeled incomplete.
- **Two runtimes:** the service still needs Node for `pdf-parse`, and the schema still needs the Prisma CLI.
- **API hardening:** authentication and authorization are necessary before any network exposure.
- **Not built:** hybrid keyword search, reranking, managed tracing, background workers, Terraform, and Kubernetes. Running on a single EC2 instance is described in [docs/deploy-ec2.md](docs/deploy-ec2.md).

## Next milestones

The shared LLM tools, HTTP tools, MCP server, and tool testing screen in [ROADMAP.md](ROADMAP.md) are on hold. Other open work:

1. An HNSW index, before the chunk table grows.
2. Authentication and orphaned-object cleanup.
3. A small evaluation set for citation quality.
