# System overview

**Last verified against repository:** 2027-01-01 (`backend/`, `prisma/schema.prisma`, `compose.yaml`)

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

## Where each stage lives

| Stage | Where |
|---|---|
| Upload and validation | `backend/rag_backend/upload.py` |
| S3 storage | `backend/rag_backend/s3.py` |
| Database access | `backend/rag_backend/db.py`, schema in `prisma/schema.prisma` |
| Text extraction | `backend/rag_backend/pdf.py`, which runs `backend/extract_pdf.mjs` |
| Chunking | `backend/rag_backend/chunking.py` |
| Embeddings | `backend/rag_backend/embeddings.py` |
| Extraction flow | `backend/rag_backend/extract.py` |
| Vector search | `backend/rag_backend/retrieval.py`, `search.py` |
| Answers with citations | `backend/rag_backend/chat.py` |
| Admin page | `backend/rag_backend/admin.py`, `templates/`, `static/` |

There is no vector similarity index yet.

## Service

One FastAPI service provides the JSON API and the admin page.
See [backend/README.md](../../backend/README.md).

```mermaid
flowchart LR
    Client[API client] --> Python[FastAPI backend]
    Site[Browser page on another site] -->|upload, extract, search, or chat with foreign Origin| Refused
    Python --> DB[(PostgreSQL with pgvector)]
    Python --> S3[(Amazon S3)]
    Python --> OpenAI[OpenAI embeddings and chat]
    Python --> Parser[Node pdf-parse process]
    Python --> Vocabulary[Bundled cl100k_base vocabulary]
    Python --> Logs[JSON timing events on stdout]
    Prisma[Prisma CLI migrations] -->|create tables| DB
    Admin[Admin browser on localhost] --> AdminPage[FastAPI admin page]
    AdminPage -->|list documents| Python
    AdminPage -->|upload PDF, extract text, search, or ask| Origin{Local host and same origin?}
    Origin -->|yes| Python
    Origin -->|no| Refused[HTTP 403]
```

The admin page reads and uploads documents, extracts their text, and searches
it through the same functions as the JSON API. Admin uploads, extractions, and
searches must pass the origin check. For answers, the page calls
`POST /api/chat` directly. `POST /api/upload`, `/api/extract`, `/api/search`,
and `/api/chat` apply the check when the request has an `Origin` header, so
clients that are not browsers are unaffected.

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
    participant B as Admin browser
    participant A as FastAPI admin routes
    participant U as receive_upload
    participant S as Amazon S3
    participant D as PostgreSQL
    Note over B: Check file, type, and 10 MB limit
    B->>A: POST /admin/documents
    alt Host is not local or Origin does not match
        A-->>B: HTTP 403, body not read
    else Same origin
        A->>U: Validate and store
        alt File is refused
            U-->>A: UploadError
            A-->>B: HTTP 400 with message
        else File is valid
            U->>S: Store PDF
            U->>D: Insert document
            alt Storage fails
                U-->>A: UploadError
                A-->>B: HTTP 500 with safe message
            else Stored
                U-->>A: Document
                A-->>B: HTTP 200 and documents-changed
                B->>A: GET /admin/documents
                A-->>B: Updated list
            end
        end
    end
    Note over B: A lost connection or timeout says the PDF may have been saved
```

```mermaid
sequenceDiagram
    participant B as Admin browser
    participant A as FastAPI admin routes
    participant E as extract_document
    participant S as Amazon S3
    participant D as PostgreSQL
    Note over B: Show progress and disable every Extract button
    B->>A: POST /admin/documents/{id}/extract
    alt Host is not local or Origin does not match
        A-->>B: HTTP 403, no work started
    else Same origin
        A->>E: Extract the document
        E->>D: Find the document
        E->>S: Download PDF
        Note over E: Read text and split into chunks
        E->>D: Embed and save under the advisory lock
        alt Another extraction holds the lock
            E-->>A: ExtractError
            A-->>B: HTTP 409 with message
        else A step fails
            E-->>A: ExtractError
            A-->>B: HTTP 404, 422, 500, or 502 with safe message
        else Saved
            E-->>A: Counts
            A-->>B: HTTP 200 and documents-changed
            B->>A: GET /admin/documents
            A-->>B: List showing "processed"
        end
    end
    Note over B: A lost connection or timeout says the extraction may still be running or finished
```

```mermaid
sequenceDiagram
    participant B as Admin browser
    participant A as FastAPI admin routes
    participant P as search_passages
    participant O as OpenAI
    participant D as PostgreSQL
    Note over B: Check the question and cancel any search in progress
    B->>A: POST /admin/search
    alt Host is not local or Origin does not match
        A-->>B: HTTP 403, body not read
    else Same origin
        A->>P: Search for the question
        alt Question is invalid
            P-->>A: SearchError
            A-->>B: HTTP 400 with message
        else Question is valid
            P->>O: Embed the question
            P->>D: Select the 5 closest chunks by cosine distance
            alt A step fails
                P-->>A: SearchError
                A-->>B: HTTP 500 with safe message
            else Search succeeds
                P-->>A: Chunks with distances
                A->>D: Look up filenames when there are chunks
                A-->>B: HTTP 200 with ranked passages or empty message
            end
        end
    end
    Note over B: Any failure removes earlier passages and keeps the question for a retry
```

```mermaid
sequenceDiagram
    participant C as Admin page or other client
    participant P as FastAPI chat route
    participant O as OpenAI
    C->>P: POST /api/chat (text/event-stream)
    Note over C,P: A foreign Origin gets HTTP 403 before the body is read
    Note over P: Retrieve the 5 closest chunks
    P->>O: Start streamed answer
    P-->>C: sources event
    loop Until the answer ends or the client disconnects
        O-->>P: Next chunk
        P-->>C: delta event
    end
    alt Answer is complete
        P-->>C: done event
    else Model fails or stops early
        P-->>C: error event
        Note over C: Keep the partial text and label it incomplete
    else Stop or a lost connection
        C--xP: Disconnect
        Note over C: Keep the partial text and label it incomplete
    end
    P->>O: Close stream
```

```mermaid
sequenceDiagram
    participant P as extract_document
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

- Python 3.12 and FastAPI, with Jinja2 templates and htmx for the admin page
- `psycopg` for database access
- Prisma CLI 7.x for the schema and migrations only
- PostgreSQL 17 via the `pgvector/pgvector:pg17` Docker image (not plain
  `postgres:17` — see [ADR-019](../adr/019-pgvector-for-embeddings.md))
- pgvector extension for embedding storage and similarity search
- Amazon S3 (`boto3`) for original PDF bytes
- OpenAI `text-embedding-3-small` embeddings (see
  [ADR-020](../adr/020-embedding-provider-and-model.md)) and `gpt-4.1-mini`
  answers
- `pdf-parse` on Node for text extraction
- `tiktoken` (`cl100k_base` encoding) for token-aware chunking

See [ingestion-pipeline.md](ingestion-pipeline.md) and
[retrieval-pipeline.md](retrieval-pipeline.md) for per-stage detail, and
the `adr/` folder for the reasoning behind each choice.
