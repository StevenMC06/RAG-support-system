# Retrieval pipeline

**Last verified against repository:** 2027-01-01

Covers what happens after embeddings exist. See
[ingestion-pipeline.md](ingestion-pipeline.md) for how they are written.

## Search

Implementation: `search.py`, `retrieval.py`, and `db.py` in
`backend/rag_backend/`. Used by `POST /api/search` and `POST /admin/search`.

1. Validate the question: text, not blank, at most 2,000 characters.
2. Embed it with the same model as ingestion (`text-embedding-3-small`). The
   query and the corpus must share an embedding space.
3. Select the 5 closest chunks with a non-null embedding, ordered by
   `embedding <=> query` (cosine distance), with parameterized SQL.
4. Return each chunk's ID, document ID, chunk index, content, and distance.

There is no distance cutoff, so a question with no good answer still returns
the closest chunks.

## Answers

Implementation: `backend/rag_backend/chat.py`, `POST /api/chat`.

1. Retrieve the 5 closest chunks as above.
2. Send only those chunks and the question to `gpt-4.1-mini`. With no chunks,
   return a fixed message and do not call the model.
3. Return the answer and its citations as JSON or as a stream. See
   [streaming chat](../operations/streaming-chat.md).

## Not built: similarity index

Search compares the question with every stored vector. For cosine distance
(`<=>`), an HNSW index would use the `vector_cosine_ops` operator class.

## Not built: background embedding worker

Extraction embeds synchronously. A later version could split the work:

```text
Upload → extract/chunk/persist → background embedding worker → persist vectors
```

Keep the module boundaries clean (per
[ADR-004](../adr/004-thin-routes-isolated-services.md)) so a queue or worker
can be added without redesigning the data model.
