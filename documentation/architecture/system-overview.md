# System overview

**Last verified against repository:** 2026-09-01 (routes, `prisma/schema.prisma`, `lib/`, `compose.yaml` read directly)

## Target pipeline

```text
Browser upload
  → validate
  → store PDF in S3
  → store metadata in PostgreSQL
  → extract text
  → chunk text
  → generate embeddings
  → store/search vectors with pgvector
  → retrieve context
  → generate an answer
```

## Implemented vs. planned

| Stage | Status | Where |
|---|---|---|
| Upload + validation | Implemented | `app/api/upload/route.ts` |
| S3 storage | Implemented | `lib/s3.ts` |
| Document metadata | Implemented | `prisma/schema.prisma` (`Document`), `app/api/upload/route.ts` |
| Text extraction | Implemented | `app/api/extract/route.ts` (via `pdf-parse`) |
| Chunking | Implemented | `lib/chunkTest.ts` |
| Embedding generation | Implemented | `lib/embeddings.ts` (OpenAI `text-embedding-3-small`) |
| Embedding **persistence** | **Not implemented** | see below |
| Vector similarity index | Not implemented | — |
| `/api/search` (retrieval) | Not implemented | — |
| Chat/answer generation with citations | Not implemented | — |

The single blocking gap right now: `app/api/extract/route.ts` computes
embeddings and checks `embeddings.length === chunks.length`, but
`prisma.documentChunk.createMany(...)` only writes `documentId`,
`chunkIndex`, `content`, and `tokenCount` — the embedding vectors are
computed and then discarded. Until chunk rows are written with their
vectors attached, this is a **document chunking pipeline, not a
retrievable RAG index**. Full detail and the concrete next step are in
[status.md](../status.md).

## Python backend

The Python service in `backend/` runs beside the Next.js app and is optional.
It serves the same API routes and uses the same database, bucket, and models.
See [backend/README.md](../../backend/README.md).

```mermaid
flowchart LR
    Client[API client] --> Next[Next.js API routes]
    Client -. optional python profile .-> Python[FastAPI backend]
    Next --> DB[(PostgreSQL with pgvector)]
    Python --> DB
    Next --> S3[(Amazon S3)]
    Python --> S3
    Next --> OpenAI[OpenAI embeddings and chat]
    Python --> OpenAI
    Python --> Parser[Node pdf-parse process]
    Python --> Vocabulary[Bundled cl100k_base vocabulary]
    Next --> Logs[JSON timing events on stdout]
    Python --> Logs
    Admin[Admin browser on localhost] --> AdminPage[FastAPI admin page]
    AdminPage --> Python
```

The admin page is part of the FastAPI service. It reads documents through the
same function as the JSON API.

```mermaid
sequenceDiagram
    participant B as Admin browser
    participant A as FastAPI admin routes
    participant L as load_documents
    participant D as PostgreSQL
    B->>A: GET /admin
    A-->>B: Page showing "Loading documents"
    B->>A: GET /admin/documents
    A->>L: Load the newest 100
    L->>D: Select documents
    alt Query succeeds
        D-->>L: Rows
        L-->>A: Documents
        A-->>B: HTML table or empty message
    else Query fails
        L-->>A: Error
        A-->>B: HTTP 500
    end
    Note over B: Any failed request shows the page's own error message and Retry
```

```mermaid
sequenceDiagram
    participant C as Client
    participant P as FastAPI chat route
    participant O as OpenAI
    C->>P: POST /api/chat (text/event-stream)
    P->>O: Start streamed answer
    loop Until the answer ends or the client disconnects
        O-->>P: Next chunk
        P-->>C: delta event
    end
    P->>O: Close stream
```

```mermaid
sequenceDiagram
    participant P as FastAPI extract route
    participant D as PostgreSQL
    participant O as OpenAI
    P->>D: Begin and try advisory lock
    alt Lock is busy
        P->>D: Roll back (409)
    else Lock acquired
        P->>O: Embed batches, retries share the time left
        alt Embedding fails
            P->>D: Roll back (502)
        else Embeddings returned
            P->>D: Replace chunks, write vectors, mark processed
            alt Write fails or five minutes pass
                P->>D: Roll back (500)
            else In time
                P->>D: Commit (200)
            end
        end
    end
```

## Why this order

Ingestion is built and verified end-to-end before retrieval/chat, per
[ADR-002](../adr/002-ingestion-before-retrieval.md) — a chat feature can't
be trustworthy on top of an unverified ingestion path.

## Stack

- Next.js API routes, TypeScript
- Prisma (`@prisma/client` / `prisma` 7.x, using the `prisma-client`
  generator with a custom client output at `app/generated/prisma`)
- PostgreSQL 17 via the `pgvector/pgvector:pg17` Docker image (not plain
  `postgres:17` — see [ADR-019](../adr/019-pgvector-for-embeddings.md))
- pgvector extension for embedding storage and similarity search
- Amazon S3 (`@aws-sdk/client-s3`) for original PDF bytes
- OpenAI `text-embedding-3-small` embeddings (see
  [ADR-020](../adr/020-embedding-provider-and-model.md))
- `pdf-parse` (`PDFParse`) for text extraction
- `js-tiktoken` (`cl100k_base` encoding) for token-aware chunking

See [ingestion-pipeline.md](ingestion-pipeline.md) and
[retrieval-pipeline.md](retrieval-pipeline.md) for per-stage detail, and
the `adr/` folder for the reasoning behind each choice.
