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

## Admin page

With the service running, open <http://127.0.0.1:8000/admin>. The page lists the newest 100 documents, uploads PDFs, starts text extraction, searches the extracted text, and answers questions about it.

| Route | Returns |
| --- | --- |
| `GET /admin` | The page, which then requests the list |
| `GET /admin/documents` | The list as an HTML fragment, or HTTP 500 with an error fragment |
| `POST /admin/documents` | The upload result as an HTML fragment: 200, 400 for a refused file, 403 for a cross-site request, or 500 when storage fails |
| `POST /admin/documents/{id}/extract` | The extraction result as an HTML fragment: 200, 403 for a cross-site request, or the same error status as `POST /api/extract` |
| `POST /admin/search` | The matching passages as an HTML fragment: 200, 400 for an invalid question, 403 for a cross-site request, or 500 when the search fails |
| `GET /admin/static/...` | Stylesheet, page scripts, and bundled htmx |

`GET /admin/documents` and `GET /api/upload` both call `load_documents()` in `rag_backend/upload.py`. One returns HTML and the other returns JSON. `POST /admin/documents` and `POST /api/upload` share `receive_upload()` in the same way, and `POST /admin/documents/{id}/extract` and `POST /api/extract` share `extract_document()`, and `POST /admin/search` and `POST /api/search` share `search_passages()`.

### Upload

The page checks that a file is chosen, that its type is `application/pdf`, and that it is at most 10 MB before sending it. The server applies its own checks again. Neither inspects the file content.

A successful upload sends `HX-Trigger: documents-changed`, which reloads the list. List requests run one at a time, so an older response cannot replace a newer list.

The page shows a server message only when the response has the `X-Admin-Fragment` header. After any other failure, or after 120 seconds, the PDF may already be stored, so the page asks the user to refresh the list before trying again.

`POST /admin/documents` requires a `Host` of `localhost`, `127.0.0.1`, or `[::1]`, and an `Origin` that matches the request's scheme and host. Other requests get HTTP 403 before the body is read. `POST /api/upload` applies the same check only when the request has an `Origin` header, which browsers send on every POST. `POST /api/extract`, `/api/search`, and `/api/chat` do the same, because a page on another site could otherwise start OpenAI work without being able to read the answer. They keep their own JSON error shape, and refused search and chat requests still get an `X-Request-ID` and a timing event. `curl` and other clients that send no `Origin` keep working. This check is not in the TypeScript routes.

### Extraction

Each document has an Extract button, or Extract again once it is processed. Extracting again replaces the stored chunks.

The page runs one extraction at a time. While it runs, a panel shows the filename and a moving bar, and every Extract button is disabled. The bar shows activity, not a percentage. One form above the list sends the request, so refreshing the list does not lose the result. A successful extraction sends `documents-changed`, which reloads the list with the new status.

A second tab or an API client can request the same document. The advisory lock in `replace_document_chunks()` refuses the second one with HTTP 409. The lock is taken after the PDF is downloaded and read, so those steps can repeat, but embeddings and chunks cannot be written twice at once.

The page waits up to 7 minutes: 5 for the database transaction, 1 for reading the PDF, and 1 for the download. After a timeout, a lost connection, or a response without `X-Admin-Fragment`, the extraction may still be running or may have finished, so the page asks the user to refresh the list before trying again. Reloading the page hides the progress panel but does not stop the extraction.

`POST /admin/documents/{id}/extract` requires a local `Host` and a matching `Origin`, as admin uploads do.

### Search

The page sends the question to `POST /admin/search` and shows the 5 closest passages, closest first. Each one has its filename, document ID, chunk number, distance, and full text.

The question is embedded with OpenAI, and passages are ordered by cosine distance: 0 means the same direction, and higher numbers mean less similar text. There is no cutoff, so a question with no good answer still returns the closest passages. The result is empty only when no document has been extracted.

Search results identify a document by ID. The admin route looks up the filenames with a second query, so `POST /api/search` returns the same fields as before.

The page refuses blank questions and questions longer than 2,000 characters before sending them, and the server checks again. Starting a new search cancels the previous one in the page, so an older response cannot replace a newer one. The server may still finish the cancelled search.

The page waits up to 60 seconds. After a failure it removes the earlier passages and keeps the question, so pressing Search again retries. Searching stores nothing, so repeating it is safe.

`POST /admin/search` requires a local `Host` and a matching `Origin`, as admin uploads do. Its retrieval, embedding, and database timing events share a request ID, but there is no request event or `X-Request-ID` header.

### Answers

This section is a port of the question form in `app/page.tsx`. It sends the question to `POST /api/chat` with `Accept: text/event-stream` and shows the answer as it arrives, followed by each source's document ID, chunk number, and distance. There is no separate admin route, and `chat.py` is unchanged.

`static/answers.js` reads the stream with the same rules as `lib/chat-stream-client.ts`. Only a `done` event means the answer is complete. If the stream ends without it, sends an `error` event, or is malformed, the page keeps the text so far, labels it "Answer (incomplete)", and says the answer was interrupted. It never displays the server's error text. The question stays in the field, so asking again retries.

Stop closes the connection. The server then closes the model stream, or never starts it if the search was still running. Embedding and database work that already started can still finish. The page has no time limit for answers, as in the TypeScript page.

See [streaming chat](../documentation/operations/streaming-chat.md) for the event format.

### List errors and styles

When a list request fails for any reason, including a proxy error or a stopped server, the page shows its own message with Retry. It never displays the response text.

Colors, type sizes, and spacing are CSS variables at the top of `rag_backend/static/admin.css`. `htmx.min.js` is version 2.0.11 from the `htmx.org` npm package (0BSD license), so the page needs no CDN.

The page and the API have no login. Compose publishes the backend on `127.0.0.1` only, and `uvicorn` uses the same address by default. Do not expose the service to a network until it has authentication.

The remaining phases are in [ROADMAP.md](../ROADMAP.md).

## Tests

```bash
cd backend
pytest
```

Most tests mock database, S3, and OpenAI access. They do not prove a live S3 or OpenAI path.

When `DATABASE_URL` is set, three test files connect to that database. The pgvector tests cover chunk replacement, rollback, the advisory lock (also through the admin route), the time limit, and distance ordering (also through the admin search). Tests that insert a document delete it afterward, and the `uploadedAt` test sets the timezone only for its own connections. When the database or pgvector is unavailable, these checks are skipped locally. In CI, the pgvector tests fail instead.

### Browser tests

```bash
cd backend
playwright install --only-shell chromium
pytest browser_tests
```

These tests open `/admin` in headless Chromium against a local server with mocked storage, so they need no database or S3. For the list, they check that a plain 502, a refused connection, and an application error each show the page's own message, and that Retry restores the list and keyboard focus. For uploads, they check validation, progress, failures and retry, the time limit, the list refresh, and that a form on another site stores nothing. For extraction, they check progress across a list refresh, duplicate submits, failures and retry, the time limit, the status update, and that a form on another site starts nothing, also through the JSON extract, search, and chat routes. For search, they check ranked passages, loading, invalid questions, empty results, failures and retry, the time limit, that an older response cannot replace a newer one, that long text and markup stay contained, and that a form on another site starts nothing. For answers, they check streaming, sources, Stop during the search and during the answer, interrupted answers and retry, contained text, and the stream parser. The install command downloads the browser once per Playwright version.

Plain `pytest` does not run them. They are a separate command because Playwright's synchronous API can conflict with the async code in the other tests. CI runs both.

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
| `POST /api/extract` (`app/api/extract/route.ts`) | `POST /api/extract` | Same validation, 400/404/409/422/500/502 bodies, success body, embedding batches of 64, advisory lock, transactional replace, and `processed` status. |
| `lib/chunkTest.ts` | `rag_backend.chunking.chunk_text` | Same tokenizer, cleaning, sentence split, and overlap rules. |
| `lib/s3.ts` `downloadFromS3` | `rag_backend.s3.download_pdf` | Reads the stored object key from the configured bucket. |
| `lib/telemetry.ts` | `rag_backend.telemetry` | Same event names, fields, error categories, and request ID linking. |
| `lib/embeddings.ts` | `rag_backend.embeddings` | `text-embedding-3-small`, float encoding, batches of 64. |
| `POST /api/search` (`app/api/search/route.ts`) | `POST /api/search` | Same question validation, trimmed question, 5-result limit, cosine-distance ordering, and `{ success, question, results }` body. |
| `lib/retrieval.ts` `retrieveChunks` | `rag_backend.retrieval.retrieve_chunks` | Embeds the trimmed question, requires a finite 1536-dimension vector, and searches chunks with a non-null embedding. |
| `POST /api/chat` (`app/api/chat/route.ts`) | `POST /api/chat` | Same question validation, retrieval, `gpt-4.1-mini` prompt, JSON fallback, SSE events, and `X-Request-ID` header. |

PDF text is extracted with the same `pdf-parse` engine as the TypeScript route, including its default `-- n of m --` page markers. See [PORT_PLAN.md](PORT_PLAN.md).

Streaming chat waits for the next model chunk and a client disconnect at the same time, so each chunk is forwarded when it arrives. Search and chat embedding calls use the OpenAI SDK default timeout, as in TypeScript. Extract embedding calls also use the SDK retries. All attempts for a batch share the time left in the extract transaction.

Each statement in the extract transaction may run only for the time left in the five-minute limit. An expired transaction is rolled back and returns HTTP 500.

The `cl100k_base` vocabulary is stored in `rag_backend/tiktoken_cache`, so startup needs no network access. `tiktoken` checks its hash when loading it. Setting `TIKTOKEN_CACHE_DIR` overrides this location.

Search, chat, retrieval, embedding, and answer generation write the same JSON timing events to standard output as `lib/telemetry.ts`. The request event ID matches `X-Request-ID`. See [request timing](../documentation/operations/request-timing.md).

As in TypeScript, disconnecting during retrieval returns HTTP 499 and prevents the model call, but embedding and database work already running can finish.

The service exposes only the routes in the table and the admin page below. FastAPI's generated documentation pages are turned off because the TypeScript API has none.

The Python service does not run Prisma migrations. Apply them with the existing `npx prisma migrate deploy` flow. Do not change the schema from this folder.
