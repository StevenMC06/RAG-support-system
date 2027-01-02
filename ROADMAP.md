# Roadmap: admin interface and LLM tools

The project is changing from a user-facing chat app into a system that LLMs call as a tool. An admin interface stays for visual testing.

## Decisions

- Admin interface: HTMX pages served by FastAPI at `/admin`.
- `/admin/...` returns HTML and `/api/...` returns JSON. Both call the same Python functions.
- LLM access: MCP and plain HTTP, built on one shared tool definition.
- LLM permissions: search and list only.
- The Python service replaced the Next.js app, which was removed in phase 10. Its code is kept on the `lead/legacy-typescript` branch.
- Existing API behavior does not change, except that the Python `POST /api/upload`, `/api/extract`, `/api/search`, and `/api/chat` refuse cross-site browser requests.
- The backend is reachable only from localhost until real authentication exists. `HX-Request` is not proof of identity.

## Phases

Phases 6-9 are on hold. Phase 10 was done before them to finish the port.

| # | Feature | Done when | Status |
|---|---|---|---|
| 1 | Admin layout and document list | Responsive; real data; loading, empty, and error states | Done |
| 2 | PDF upload | Validation, loading, errors, list refresh, cross-site request protection | Done |
| 3 | Extraction | Progress, duplicate prevention, status update, retry | Done |
| 4 | Semantic search | Ranked passages, references, distances, empty results | Done |
| 5 | Answers | Streaming, citations, Stop, interrupted answers | Done |
| 6 | Shared LLM tools | Read-only, validated input, safe output | On hold |
| 7 | HTTP tool endpoints | Schemas, execution, errors | On hold |
| 8 | MCP server | Discovery, execution, same results as HTTP | On hold |
| 9 | Tool testing screen | Schemas, execution, raw JSON | On hold |
| 10 | Migration review | Regression tests, architecture review, Next.js removal checklist | In review |

Groups: admin frontend 1-5 and 9, LLM tools 6-7, MCP 8, migration 10. Authentication is separate work and is required before any network exposure.

## Workflow for every phase

1. Start a fresh session. Read this file and the relevant code.
2. Write a detailed plan for that phase only.
3. Save `before-tests.txt`.
4. Implement one feature with automated tests.
5. Check it in a browser when it has a screen.
6. Save `after-tests.txt`. Update the architecture diagram and the status above.
7. Stop. Codex reviews independently and writes `review.md`.

No commit, push, or next phase without approval.
