# Roadmap: admin interface and LLM tools

The project is changing from a user-facing chat app into a system that LLMs call as a tool. An admin interface stays for visual testing.

## Decisions

- Admin interface: HTMX pages served by FastAPI at `/admin`.
- `/admin/...` returns HTML and `/api/...` returns JSON. Both call the same Python functions.
- LLM access: MCP and plain HTTP, built on one shared tool definition.
- LLM permissions: search and list only.
- Next.js stays operational throughout and is marked for later removal.
- Existing API behavior does not change, except that the Python `POST /api/upload`, `/api/extract`, `/api/search`, and `/api/chat` refuse cross-site browser requests.
- The backend is reachable only from localhost until real authentication exists. `HX-Request` is not proof of identity.

## Phases

| # | Feature | Done when | Status |
|---|---|---|---|
| 1 | Admin layout and document list | Responsive; real data; loading, empty, and error states | Done |
| 2 | PDF upload | Validation, loading, errors, list refresh, cross-site request protection | Done |
| 3 | Extraction | Progress, duplicate prevention, status update, retry | In review |
| 4 | Semantic search | Ranked passages, references, distances, empty results | Not started |
| 5 | Answers | Streaming, citations, Stop, interrupted answers | Not started |
| 6 | Shared LLM tools | Read-only, validated input, safe output | Not started |
| 7 | HTTP tool endpoints | Schemas, execution, errors | Not started |
| 8 | MCP server | Discovery, execution, same results as HTTP | Not started |
| 9 | Tool testing screen | Schemas, execution, raw JSON | Not started |
| 10 | Migration review | Regression tests, architecture review, Next.js removal checklist | Not started |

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
