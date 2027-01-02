# Ingestion pipeline

**Last verified against repository:** 2027-01-01

Covers everything from `POST /api/upload` through chunk persistence. See
[retrieval-pipeline.md](retrieval-pipeline.md) for what happens after
embeddings exist.

## `POST /api/upload`

Implementation: `upload.py`, `multipart.py`, `filenames.py`, and `s3.py` in
`backend/rag_backend/`.

1. Parse `multipart/form-data`, read the `document` field.
2. Validate, in order (per
   [ADR-005](../adr/005-validate-before-side-effects.md)):
   - value is present and is a file;
   - its content type is `application/pdf`;
   - its size is at most 10 MB (`MAX_FILE_SIZE`).
3. On success: read the file into memory
   ([ADR-006](../adr/006-pdf-size-limit-and-buffer-strategy.md)), upload to
   S3 under a UUID-based key
   ([ADR-009](../adr/009-unique-prefixed-s3-keys.md)), then create the
   `Document` row **only after** the S3 upload succeeds
   ([ADR-008](../adr/008-s3-upload-before-db-row.md)).
   `Document.filename` is the sanitized display name. The S3 key stays the
   UUID from `upload_pdf` and does not use the client filename.
4. Returns `{ success: true, document }` or a 4xx/5xx error.

`sanitize_stored_filename` removes `/` and `\`, removes control characters
(U+0000–U+001F and U+007F–U+009F), trims, and caps the result at 255
Unicode code points. An empty result is stored as `document.pdf`.

## `POST /api/extract`

Implementation: `extract.py`, `s3.py`, `pdf.py`, `chunking.py`,
`embeddings.py`, and `db.py` in `backend/rag_backend/`.

Input:

```json
{ "documentId": 6 }
```

Steps:

1. Validate `documentId` is an integer.
2. Look up the `Document` row; 404 if missing.
3. Download the PDF bytes from S3 (`download_pdf`).
4. Extract text with `pdf-parse`, in a Node process.
5. Chunk the text (`chunk_text`), with:
   ```text
   targetTokens: 500
   maxTokens:    600
   overlapTokens: 75
   ```
   Chunking is semantic/token-aware
   (paragraph → sentence → token-aware grouping → overlap), counted with
   `tiktoken`'s `cl100k_base` encoding. `targetTokens` is a target, not a
   minimum — a shorter chunk at a natural boundary is preferred over
   combining unrelated content.
6. Stop with HTTP 422 if there are no chunks.
7. Begin a transaction of at most five minutes and try the document's
   advisory lock. If another extraction holds it, stop with HTTP 409.
8. Embed the chunk texts in batches of 64 (`text-embedding-3-small`, 1,536
   dimensions). Each batch must return one vector per chunk.
9. Delete any existing `DocumentChunk` rows for this document, insert the
   fresh chunks, write each embedding with a parameterized
   `UPDATE ... SET "embedding" = ...::vector`, and mark the document
   `processed`. Reprocessing is intentionally idempotent.

## Data model

From `prisma/schema.prisma`:

```prisma
model Document {
  id          Int             @id @default(autoincrement())
  filename    String
  storagePath String
  fileType    String
  fileSize    Int
  status      String
  uploadedAt  DateTime        @default(now())
  chunks      DocumentChunk[]
}

model DocumentChunk {
  id         Int      @id @default(autoincrement())
  documentId Int
  chunkIndex Int
  content    String
  tokenCount Int
  createdAt  DateTime @default(now())

  embedding Unsupported("vector(1536)")?

  document Document @relation(fields: [documentId], references: [id], onDelete: Cascade)

  @@unique([documentId, chunkIndex])
}
```

`@@unique([documentId, chunkIndex])` prevents duplicate positions within a
document while allowing every document to start at chunk index 0. See
[ADR-007](../adr/007-s3-for-files-postgres-for-metadata.md) for why files
and metadata are split this way.
