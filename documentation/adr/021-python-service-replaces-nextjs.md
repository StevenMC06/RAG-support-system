# ADR-021: The Python service replaces the Next.js app

**Status:** Accepted

## Context

The project is becoming a system that LLMs call as a tool, with an admin page
for visual testing. The FastAPI service in `backend/` reached the same behavior
as the Next.js app, so two applications were maintaining one API.

## Decision

Remove the Next.js app. `backend/` is the only application. Keep Node for three
things: `pdf-parse`, the Prisma CLI, and ESLint for the admin page scripts.

## Rationale

- One implementation of each route to change and test.
- The admin page needs no separate frontend build.
- `pdf-parse` keeps extracted text, and so chunks, the same as before.
- Prisma migrations already hold the schema history
  ([ADR-014](014-prisma-schema-migrations-source-of-truth.md)).

## Alternatives considered

- **Keep both applications.** Rejected: every change would be made twice.
- **Replace `pdf-parse` with a Python library.** Deferred: it would change
  extracted text and needs its own comparison.
- **Replace Prisma with a Python migration tool.** Deferred: it would add risk
  to the schema history without changing behavior.

## Consequences

- The thin-route rule in [ADR-004](004-thin-routes-isolated-services.md) still
  applies. Its `lib/` modules are now modules in `backend/rag_backend/`.
- The reusable Prisma client in
  [ADR-015](015-reusable-prisma-client.md) no longer exists.
- There is no public web app. The service has no login and stays on localhost.
- The old code is kept on the `lead/legacy-typescript` branch.

## Revisit when

Node is needed only for `pdf-parse`, or a Python PDF library is shown to give
equivalent text.
