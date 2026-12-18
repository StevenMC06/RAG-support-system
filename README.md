# RAG Support System

A document-backed support prototype. It stores source PDFs, extracts and chunks their text, writes embeddings, and answers questions with citations from the retrieved passages.

**Status:** development prototype. Upload, extraction, chunking, embedding writes, vector search, and cited streaming chat are implemented and covered by unit tests. A fresh environment has not been verified end to end against a live database, object store, and model provider.

## Current capabilities

- Accept PDFs up to 10 MB through `POST /api/upload`.
- Store source files in AWS S3 under unprefixed UUID-based keys such as `<uuid>.pdf` and metadata in PostgreSQL.
- Extract PDF text through `POST /api/extract`.
- Split text with the `cl100k_base` tokenizer: 500 target tokens, 600 maximum, and 75 overlap tokens.
- During extraction, create `text-embedding-3-small` embeddings and write them to `DocumentChunk.embedding` (`vector(1536)`).
- Return nearest chunks through `POST /api/search` (cosine distance, up to 5 by default).
- Answer through `POST /api/chat` with `gpt-4.1-mini`, using only the retrieved chunks as context. The page requests `text/event-stream`, shows citations, and can stop an in-progress answer. Callers that omit that `Accept` header still receive JSON.
- Attach a request ID and stage timing to search and chat calls.

## Architecture

```mermaid
flowchart TD
  Client[Client] --> Upload[Upload API]
  Upload --> S3[(AWS S3)]
  Upload --> DB[(PostgreSQL + pgvector)]
  Client --> Extract[Extraction API]
  S3 --> Extract
  Extract --> Parse[PDF parsing and token chunking]
  Parse --> Lock[Transaction: acquire document lock]
  Lock --> Embed[Generate embeddings in batches]
  Embed --> Replace[Replace chunks, write vectors, mark processed]
  Replace --> DB
  Extract --> Logs[Stage error messages]
  Client --> Chat[Chat API]
  Chat --> Validate[Validate JSON and question]
  Chat --> Search[Vector search]
  Search --> DB
  Chat --> Model[Answer model]
```

Next.js route handlers provide the API boundary. S3 holds original PDFs. PostgreSQL holds document metadata, chunks, and embeddings through Prisma and pgvector. Chat retrieves chunks before calling the model, and returns those chunks as citations. Citations identify retrieved passages; they are not a claim that every sentence is supported by every source.

Important files: `app/api/upload/route.ts`, `app/api/extract/route.ts`, `app/api/search/route.ts`, `app/api/chat/route.ts`, `lib/s3.ts`, `lib/chunkTest.ts`, `lib/retrieval.ts`, and `prisma/schema.prisma`. Despite its name, `chunkTest.ts` contains the chunking implementation.

## Run locally

Prerequisites: a Node.js version supported by the locked Next.js release, npm, Docker Compose, an AWS S3 bucket with permission to put and get objects, and an OpenAI API key. Use non-sensitive sample PDFs.

```bash
git clone https://github.com/StevenMC06/RAG-support-system.git
cd RAG-support-system
npm ci
docker compose up -d postgres
```

`docker compose up -d postgres` starts only the database, on host port 5433, for `npm run dev`. `docker compose up -d --build` also builds and runs the Next.js app on port 3000. Do not run that and `npm run dev` at the same time. Inside Compose the app uses `postgres:5432`, not `localhost:5433`.

Copy `.env.example` to an untracked `.env` file:

```dotenv
DATABASE_URL=postgresql://rag_user:rag_password@localhost:5433/rag_support
AWS_REGION=your-aws-region
AWS_BUCKET_NAME=your-development-bucket
AWS_ACCESS_KEY_ID=your-development-access-key
AWS_SECRET_ACCESS_KEY=your-development-secret-key
OPENAI_API_KEY=your-openai-api-key
```

For an EC2 instance role or a local AWS profile, omit the static access keys so the AWS SDK can use its default credential provider chain.

The database credentials match the local Compose configuration and are for local development only. Never commit real AWS or OpenAI credentials. `lib/embeddings.ts` reads `OPENAI_API_KEY`. The chat route uses the OpenAI SDK default for the same variable.

```bash
npx prisma generate
npx prisma migrate deploy
npm run dev
```

Open http://localhost:3000. These setup commands follow the committed configuration; a fresh end-to-end environment has not yet been verified.

## API smoke check

```bash
curl -X POST http://localhost:3000/api/upload -F 'document=@sample.pdf'
curl -X POST http://localhost:3000/api/extract -H 'Content-Type: application/json' -d '{"documentId":1}'
curl -X POST http://localhost:3000/api/search -H 'Content-Type: application/json' -d '{"question":"What does the document say about refunds?"}'
curl -X POST http://localhost:3000/api/chat -H 'Content-Type: application/json' -H 'Accept: text/event-stream' -d '{"question":"What does the document say about refunds?"}'
```

Replace `1` with the ID returned by your upload. Extraction must finish before search or chat can retrieve that document. Successful extraction returns chunk and embedding counts. Search returns ranked chunks. Streaming chat emits `sources`, `delta`, and `done` events.

## Validation

```bash
npm test
npm run test:coverage
npm run lint
npx tsc --noEmit
npm run build
```

`npm test` runs Vitest. The tests mock storage, the database, and the model provider; they do not prove a live retrieval path. `npm run test:coverage` is what CI runs, followed by lint and build (`.github/workflows/quality.yml`). The production build needs `AWS_REGION` set because the S3 client is created when route modules load; CI uses a placeholder and does not call AWS. Integration checks still require the configured database, bucket, and API key.

## Engineering decisions and limitations

- **UUID object keys** avoid filename collisions; they do not deduplicate retries.
- **Token-based chunking** makes chunk size explicit for embedding inputs. Chunk quality and overlap still need retrieval evaluation.
- **Extraction concurrency:** a transaction-scoped advisory lock rejects overlapping extracts for the same document with HTTP 409 before embeddings are requested. The database transaction remains open during embedding calls and has a five-minute timeout.
- **Embedding writes** happen inside extraction. Chunk deletion, insertion, and vector updates run in one database transaction, with one parameterized update per vector.
- **No similarity index yet.** Search orders by cosine distance (`<=>`) without an HNSW index. That is fine for a small local corpus and will not stay fine as the table grows. Add the index only after confirming vectors in a live database.
- **Cross-service recovery:** S3 upload can succeed while metadata creation fails, leaving an orphaned object. Cleanup and idempotency are planned.
- **Processing status:** `uploaded` is set on upload; `processed` is set in the chunk replacement transaction after vectors are written. Failed extraction keeps the previous status. Search only returns chunks whose embedding is non-null.
- **Streaming:** Stop aborts the browser request and prevents answer generation from starting after a cancelled retrieval. Embedding and database work already running is not interrupted. Partial text stays on screen and is labeled incomplete.
- **API hardening:** authentication, authorization, consistent validation/errors, and removal of PDF-buffer logging remain necessary before public deployment.
- **Not built:** hybrid keyword search, reranking, managed tracing, background workers, Terraform, and Kubernetes. A single EC2 instance with Docker Compose and a reverse proxy is described in [docs/deploy-ec2.md](docs/deploy-ec2.md).

## Next milestones

1. Confirm stored vectors on a real document, then add an HNSW index.
2. Authentication, safer upload handling, and orphaned-object cleanup.
3. A small evaluation set for citation quality.

The immediate goal is a trustworthy MVP. Deployment scaling comes after the core pipeline is reliable.
