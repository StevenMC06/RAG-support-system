# Phase 10 plan: Migration review

Scope: the migration review row in [ROADMAP.md](../../ROADMAP.md). Check the Python service with real services, then remove the Next.js app. This phase adds no features. Phases 6-9 stay on hold.

## Goal

The repository has one application, in Python. Nothing that it, its tests, or the database schema needs is lost.

## Steps

1. Save `before-tests.txt`.
2. Build and run the backend Docker image with the real database, S3 bucket, and OpenAI key. Upload, extract, search, and ask once through `/admin`, then delete the test data.
3. Compare the TypeScript tests with the Python tests and port missing cases.
4. Remove the Next.js app and update Compose, CI, and the documentation.
5. Create the schema in an empty database and rebuild the image with the smaller npm setup.
6. Save `after-tests.txt`.

## What stays from Node

| Part | Why |
|---|---|
| `pdf-parse`, `backend/extract_pdf.mjs` | The Python service reads PDFs with it. It is the only production npm dependency. |
| `prisma/`, `prisma.config.ts`, the `prisma` CLI | They create the database schema, locally and in CI. |
| ESLint | It also checked the admin page scripts. The Next.js rules are replaced by ESLint's recommended rules. |

## Live check

Run on 2027-01-01 with the backend Docker image, the local `rag-postgres` database, the development S3 bucket, and OpenAI. A headless Chromium browser used `/admin` with a one-page PDF written for this test.

| Check | Result |
|---|---|
| Image builds, container is healthy | Yes; `GET /api/health` returned `{"ok":true}` |
| Upload | HTTP 200 in 1.4 s. The S3 object had the same size and MD5 as the file. |
| Extract | HTTP 200 in 2.8 s; status changed to `processed` |
| Vectors stored | 1 chunk, 1 non-null vector, 1,536 dimensions, length 1.0 |
| Search | HTTP 200 in 1.3 s; the test passage was first at distance 0.274, and the next was 0.885 |
| Answer | HTTP 200 in 2.2 s; streamed the correct answer (47 days) and cited the test passage |
| Browser errors | None |
| Cleanup | S3 object deleted and confirmed missing (404). Document row and its chunk deleted. The three earlier documents and their chunks were unchanged. |

OpenAI calls: 3 embeddings and 1 answer. One question is not a measure of answer quality.

After the removal, the rebuilt image read the same PDF, and its health check and document list worked with the real database. The paid calls were not repeated. The only later change to the application code is one docstring. The image went from 2.76 GB to 996 MB.

## Test coverage comparison

| TypeScript tests | Python tests |
|---|---|
| Health, search, upload, extract routes | `test_health.py`, `test_search.py`, `test_upload.py`, `test_filenames.py`, `test_extract.py`, `test_pgvector.py` |
| Chat route | `test_chat.py`. Three groups were missing and are now ported: the `Accept` rules, a model that fails to start, and the remaining kinds of incomplete output. |
| `chunkTest`, `embeddings`, `retrieval`, `s3`, `telemetry` | `test_chunking.py`, `test_embeddings.py`, `test_openai_client.py`, `test_retrieval.py`, `test_s3.py`, `test_telemetry.py` |
| `chat-stream-client` | `browser_tests/test_admin_answers_browser.py` |

Not carried over:

- Classification of Prisma error codes, because the service does not use the Prisma client.
- The `tool` kind of timing event, which nothing used.
- The chat page's timing messages in the browser console.
- A request cancelled before the route starts. The service checks for a disconnect during retrieval and later, and those cases are tested.

## Removal checklist

| Item | Done |
|---|---|
| Old code is on `lead/legacy-typescript`, identical to what was removed | Yes |
| `app/`, `lib/`, `public/`, root `Dockerfile`, and the Next.js, Tailwind, TypeScript, and Vitest configuration removed | Yes |
| npm packages reduced to `pdf-parse`, `prisma`, and ESLint; no kept package changed version except `globals` | Yes |
| Prisma client generator removed; migrations create the full schema in an empty database with no drift | Yes |
| Compose has only `postgres` and `backend`; the `python` profile is gone, so `docker compose up` starts the backend | Yes |
| CI: the TypeScript job is removed; the Python job runs ESLint, applies the migrations, and runs all tests | Yes |
| Current documentation describes only the Python service | Yes |

Older decision records, earlier phase plans, and the archive keep their original text. [documentation/README.md](../README.md) says which branch their paths refer to.

## Not verified

- CI on GitHub, until the branch is pushed.
- The EC2 steps in [deploy-ec2.md](../../docs/deploy-ec2.md).
