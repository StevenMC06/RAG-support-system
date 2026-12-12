# Ingestion pipeline

**Last verified against repository:** 2026-12-12

Covers everything from `POST /api/upload` through chunk persistence. See
[retrieval-pipeline.md](retrieval-pipeline.md) for what happens after
embeddings exist.

## `POST /api/upload`

Implementation: `app/api/upload/route.ts`, `lib/s3.ts`.

1. Parse `multipart/form-data`, read the `document` field.
2. Validate, in order (per
   [ADR-005](../adr/005-validate-before-side-effects.md)):
   - value is present and is a `File`;
   - `type === "application/pdf"`;
   - `size <= 10 MB` (`MAX_FILE_SIZE` in the route).
3. On success: convert to a `Buffer` via `arrayBuffer()`
   ([ADR-006](../adr/006-pdf-size-limit-and-buffer-strategy.md)), upload to
   S3 under a UUID-based key
   ([ADR-009](../adr/009-unique-prefixed-s3-keys.md)), then create the
   `Document` row **only after** the S3 upload succeeds
   ([ADR-008](../adr/008-s3-upload-before-db-row.md)).
   `Document.filename` is the sanitized display name. The S3 key stays the
   UUID from `uploadedToS3` and does not use the client filename.
4. Returns `{ success: true, document }` or a 4xx/5xx error.

`sanitizeStoredFilename` removes `/` and `\`, removes control characters
(U+0000–U+001F and U+007F–U+009F), trims, and caps the result at 255
Unicode code points. An empty result is stored as `document.pdf`.

## `POST /api/extract`

Implementation: `app/api/extract/route.ts`, `lib/s3.ts`, `lib/chunkTest.ts`,
`lib/embeddings.ts`.

Input:

```json
{ "documentId": 6 }
```

Steps:

1. Validate `documentId` is a `number`.
2. Look up the `Document` row; 404 if missing.
3. Download the PDF bytes from S3 (`downloadFromS3`).
4. Extract text with `PDFParse` (`pdf-parse`).
5. Chunk the text (`chunkText`), with:
   ```text
   targetTokens: 500
   maxTokens:    600
   overlapTokens: 75
   ```
   Chunking is semantic/token-aware
   (paragraph → sentence → token-aware grouping → overlap), counted with
   `js-tiktoken`'s `cl100k_base` encoding. `targetTokens` is a target, not a
   minimum — a shorter chunk at a natural boundary is preferred over
   combining unrelated content.
6. Throw if zero chunks were generated.
7. Batch-embed all chunk texts in one OpenAI call
   (`createEmbeddings`, `text-embedding-3-small`, 1,536 dimensions).
8. Throw if `embeddings.length !== chunks.length`.
9. In one transaction, delete any existing `DocumentChunk` rows for this
   document, `createMany` the fresh chunks, then write each embedding with
   a parameterized `UPDATE ... SET "embedding" = ...::vector`. Reprocessing
   is intentionally idempotent.

Prisma represents `pgvector` as `Unsupported("vector(1536)")`, so the
vector is written with that `UPDATE` rather than inside `createMany`.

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
