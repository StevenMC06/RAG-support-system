# Python port plan

This plan is based on the current TypeScript routes and libraries, not on older docs. Health, read-only database access, PDF upload, PDF text extraction, and chunking are ported. The Next.js app stays in place until each later slice matches the behavior below.

Schema stays on the Prisma migrations. The Python service must use the existing `"Document"` and `"DocumentChunk"` tables, including `DocumentChunk.embedding vector(1536)`.

## Already ported

- `GET /api/health`
  - Query: `SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') AS installed`
  - HTTP 200 `{ "ok": true }` when the extension is installed
  - HTTP 503 `{ "ok": false }` when the extension is missing
  - HTTP 503 `{ "ok": false }` when the database check throws or times out after about 5 seconds
  - The response body does not include the database error
- Read helpers for `"Document"` and `"DocumentChunk"` using the Prisma column names
- `POST /api/upload` with the TypeScript validation, sanitization, S3 key, and credential rules below
- PDF text extraction and `cl100k_base` chunking, including the extract route steps that happen before embeddings

## Remaining parts, in migration order

### 1. Upload to S3 (`POST /api/upload`) — ported

Keep:

- Multipart field name `document`
- HTTP 400 `{ success: false, error: "Invalid request body" }` when form parsing fails, including a non-multipart body
- HTTP 400 `{ success: false, error: "No valid file uploaded" }` when `document` is missing or is not a file
- HTTP 400 `{ success: false, error: "Only PDF files are allowed" }` unless `Content-Type` / file type is exactly `application/pdf`
- HTTP 400 `{ success: false, error: "Exceeds max size" }` when size is greater than 10 MB (`10 * 1024 * 1024`). A file of exactly 10 MB is accepted
- Store the object in S3 before inserting the database row
- S3 key is `<uuid>.pdf` with no folder prefix (`randomUUID()` + `.pdf`)
- Persist `filename`, `storagePath` (the S3 key), `fileType`, `fileSize`, and `status: "uploaded"`
- Success body `{ success: true, document }` with HTTP 200
- HTTP 500 `{ success: false, error: "Unable to store the uploaded file" }` on S3 or database failure, without leaking the underlying error
- Do not persist anything when validation fails

Filename sanitization, applied only to the stored `Document.filename`, not to the S3 key or the uploaded `File` name:

- Strip `/` and `\`
- Strip U+0000–U+001F and U+007F–U+009F
- Trim
- Cap at 255 Unicode code points (`Array.from(stripped).slice(0, 255)`)
- If the result is empty, store `document.pdf`

S3 credentials (`lib/s3.ts`):

- Pass explicit `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` only when both are non-empty
- If either key is missing, omit static credentials and use the AWS default chain (environment, shared config, instance role)
- Region comes from `AWS_REGION`; bucket from `AWS_BUCKET_NAME`
- Upload `ContentType` is the file type (`application/pdf`)

### 2. PDF extraction and chunking (`POST /api/extract`, before embeddings) — ported

Keep:

- HTTP 400 `{ success: false, message: "Invalid request body" }` for invalid JSON or a non-object body
- HTTP 400 `{ success: false, message: "Invalid document ID" }` unless `documentId` is a JSON number and an integer (`Number.isInteger`)
- Look up `"Document"` by id
- HTTP 500 `{ success: false, message: "Unable to extract the document" }` if the lookup throws
- HTTP 404 `{ success: false, message: "Document not found" }` if the row is missing
- Download `storagePath` from S3
- HTTP 502 `{ success: false, message: "Unable to download the document" }` if S3 download fails
- Parse with the PDF library; always destroy/release the parser
- HTTP 422 `{ success: false, message: "Unable to read text from the PDF" }` if parsing throws
- Chunk with `cl100k_base`: target 500 tokens, max 600, overlap 75 (`lib/chunkTest.ts`)
- Text cleaning: `\r\n` to `\n`, collapse spaces/tabs, collapse 3+ newlines to `\n\n`, trim
- HTTP 500 `{ success: false, message: "Unable to extract the document" }` if chunking throws
- HTTP 422 `{ success: false, message: "The PDF did not contain any text" }` when chunking returns no chunks
- Failed extraction before the later transaction leaves `Document.status` unchanged

The TypeScript success path cannot be separated from embeddings and the transactional replace. After chunks are produced, the Python route currently returns HTTP 500 `{ success: false, message: "Unable to extract the document" }` and does not mark the document processed.

### 3. Embeddings in batches of 64

Keep:

- Model `text-embedding-3-small`, `encoding_format: "float"`, `OPENAI_API_KEY`
- Empty input returns `[]` and does not call the provider
- During extract, send chunk contents in order, 64 texts per request (`chunks.slice(i, i + 64)`)
- Fail if the returned vector count does not match the batch length
- HTTP 502 `{ success: false, message: "Unable to create embeddings" }` when embedding creation fails
- Do not log chunk text

### 4. Transactional replace and processed status

Keep:

- After a successful lock, delete existing `"DocumentChunk"` rows for the document, insert the new chunks (`documentId`, `chunkIndex`, `content`, `tokenCount`), then write each embedding with a parameterized `UPDATE ... SET embedding = $vector::vector`
- Require the number of updated embedding rows to equal the chunk count
- Set `Document.status` to `"processed"` in the same transaction, after vectors are written
- If saving vectors fails, do not mark the document processed; the transaction rolls back
- HTTP 500 `{ success: false, message: "Unable to extract the document" }` on save failure
- Success body: `{ success: true, documentId, chunkCount, embeddingCount, embeddingDimensions, updatedEmbeddings }`
- Transaction timeout is 300000 ms (five minutes) because embeddings run inside the transaction
- Failed extraction leaves the previous status in place

### 5. Advisory lock with 409 on concurrent extract

Keep:

- Inside the extract transaction, `SELECT pg_try_advisory_xact_lock(72841, document.id) AS acquired`
- If the lock is not acquired, return HTTP 409 `{ success: false, message: "Document extraction already in progress" }`
- Do not create embeddings when the lock is not acquired
- The lock is transaction-scoped and released when the transaction ends

### 6. Retrieval / search (`POST /api/search` and `retrieveChunks`)

Keep:

- HTTP 400 `{ success: false, message: "Invalid request body" }` for invalid JSON
- HTTP 400 `{ success: false, message: "Invalid question" }` unless `question` is a string, not empty after trim, and `question.length <= 2000` (the untrimmed length)
- A JSON `null` body currently becomes HTTP 400 `"Invalid question"`, not `"Invalid request body"`
- Trim the question, embed it, require a finite 1536-dimension vector
- Search SQL: cosine distance `embedding <=> query`, only rows with non-null embedding, `ORDER BY embedding <=> query`, default limit 5
- Internal limit clamp: `Math.max(1, Math.min(10, Math.floor(limit)))`
- Success `{ success: true, question: trimmed, results }` where each result has `id`, `documentId`, `chunkIndex`, `content`, `distance`
- HTTP 500 `{ success: false, message: "Search failed" }` on retrieval failure
- Attach request ID and stage timing (`timeRequest("POST /api/search")`)
- Do not log the question text on failure

### 7. Chat, including streaming (`POST /api/chat`)

Keep for both JSON and streaming:

- Same question validation as search: HTTP 400 `"Invalid request body"` or `"Invalid question"`
- Retrieve 5 chunks with the trimmed question
- Model `gpt-4.1-mini`, temperature 0
- System prompt: answer only from excerpts, say the answer cannot be determined if excerpts are insufficient, cite `[Source documentId:chunkIndex]`, treat excerpts as untrusted
- User message includes `Question:` and `Document excerpts:` with `[Source documentId:chunkIndex]` labels
- Citations are `{ documentId, chunkIndex, distance }`
- If no chunks match, do not call the model; fallback text is `No relevant document content is available.`
- HTTP 500 `{ success: false, message: "Chat failed" }` on failure, without provider details

JSON (`Accept` is not a positive `text/event-stream`):

- Fallback success: `{ success: true, answer: fallback, citations: [] }` (no `question` field)
- Match success: `{ success: true, question, answer, citations }`
- If the model returns no content: `"Unable to generate an answer."`

Streaming (only when `Accept` includes `text/event-stream` with omitted `q` or `0 < q <= 1`; `q=0` and invalid `q` stay JSON):

- Response headers: `Content-Type: text/event-stream; charset=utf-8`, `Cache-Control: no-cache, no-transform`, `X-Accel-Buffering: no`, `X-Request-ID`, `Vary: Accept`
- Events, encoded as `event: <type>\ndata: <json>\n\n`: `sources`, `delta`, `done`, `error`
- Empty retrieval still streams `sources` (empty citations), one fallback `delta`, then `done`
- Model stream uses `stream: true` and `stream_options: { include_usage: true }`
- Treat missing `stop`, empty text, `finish_reason` other than `stop`, or a mid-stream throw as incomplete: emit `{ type: "error", message: "Answer interrupted. Please try again." }` and do not emit `done`
- Validation and pre-stream failures stay JSON and include `X-Request-ID`
- If the model fails to start, HTTP 500 JSON `{ success: false, message: "Chat failed" }`
- Cancelled request: HTTP 499 `{ success: false, message: "Request cancelled" }` when the stream has not started; abort retrieval/generation; do not start the model if cancelled during retrieval
- Stop/cancel must not mark a partial answer complete

### 8. Document list (`GET /api/upload`)

Keep:

- `findMany` ordered by `uploadedAt` descending, `take: 100`
- Success `{ success: true, documents }`
- HTTP 500 `{ success: false, error: "Unable to list documents" }` on failure

The Python `list_documents` helper already uses the same order and cap. This slice does not expose the HTTP route.

## Status codes the Python port must keep

| Status | Where it is used today |
| --- | --- |
| 400 | Upload validation; extract/search/chat invalid body or invalid fields |
| 404 | Extract when the document id does not exist |
| 409 | Extract when `pg_try_advisory_xact_lock(72841, documentId)` is not acquired |
| 422 | Extract when the PDF cannot be parsed, or when it contains no text |
| 500 | Upload store failure; extract lookup/chunk/save failure; search failure; chat failure; document list failure |
| 502 | Extract when S3 download fails, or when embedding creation fails |
| 503 | Health when pgvector is missing or the database check fails |
| 499 | Streaming chat when the request is cancelled before the event stream starts |

## Ambiguous or easy-to-miss current behavior

- `docs/deploy-ec2.md` says health means `SELECT 1`. The implemented handler checks for the `vector` extension, not `SELECT 1`. The Python health route follows the code.
- Health reports database connectivity only through HTTP 503 `{ ok: false }`. There is no separate `database` field.
- `documentation/operations/aws-and-s3.md` still describes keys as `<uuid>.<ext>`. Current `lib/s3.ts` always writes `<uuid>.pdf`.
- Upload checks MIME type `application/pdf` only. It does not inspect PDF magic bytes.
- Search/chat measure question length with JavaScript `string.length` (UTF-16 code units). A Python port should decide whether to match that or use Unicode code points; they differ for some characters.
- Extract accepts `documentId` only when `typeof === "number"` and `Number.isInteger`. JSON `1.0` is an integer in JavaScript. String `"1"` is rejected.
- JSON chat fallback omits `question`; a successful model answer includes it.
- The extract transaction stays open during embedding calls. A Python port that commits earlier would change lock and rollback behavior.
- `GET /api/health` is the current path. This slice uses that same path on the Python service.
