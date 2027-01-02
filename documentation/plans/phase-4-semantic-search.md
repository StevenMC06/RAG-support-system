# Phase 4 plan: Semantic search

Scope: the semantic search row in [ROADMAP.md](../../ROADMAP.md). Written answers, LLM tools, and authentication are not part of this phase.

## Goal

An admin can type a question on `/admin` and see the closest stored passages, where each one comes from, and how close it is.

## Decisions

| Topic | Decision |
|---|---|
| Route | `POST /admin/search` returns HTML. The form field is `question`. POST keeps questions out of URLs and access logs. |
| Shared code | Move validation and retrieval from `_search_sync` into `search_passages(question, trace)`, which returns the trimmed question and results or raises `SearchError(message, status)`. Both routes call it. |
| Existing API | `POST /api/search` keeps its status codes, messages, body, `X-Request-ID`, and timing events. The existing search and timing tests must pass unedited. |
| Cross-site protection | The admin route requires `is_same_origin` and answers HTTP 403 before reading the body. |
| Filenames | Search results contain a document ID but no filename. The admin route looks up the filenames with one extra query, `document_filenames(ids)`, so the JSON results do not change. If that query fails, the search fails. |
| Number of results | 5, as in the API. There is no control for it. |
| No distance cutoff | The API returns the closest passages even when none is relevant, and the page shows the same. The hint explains that lower is closer. |
| Position | Below the document list, because passages can be long and would push the list down. A "Go to search" link at the top of the page moves focus to the question. |
| Newer search wins | The form uses `hx-sync="this:replace"`. A new search cancels the one in progress, so its response is never shown. The question and button stay enabled. |
| Time limit | 60 seconds on the page. |
| Error display | The page shows a server message only when the response carries `X-Admin-Fragment`, as in earlier phases. |
| Retry | The question stays in the field, so pressing Search again retries. Searching stores nothing, so repeating it is safe. |
| Timing events | Admin searches write the existing retrieval, embedding, and database events under one generated request ID. They have no request event, like the other admin routes. |

Cancelling a search stops the page from waiting. Embedding and database work that already started on the server can still finish.

## Screen states

| State | What the user sees |
|---|---|
| Ready | A question field, Search, and a hint |
| Invalid question | "Enter a question." or "The question is longer than 2000 characters." No request is sent, and earlier passages stay |
| Searching | "Searching", with earlier passages dimmed |
| Results | "5 passages, closest first", then the question and a numbered list. Each passage has its filename, document ID, chunk number, distance, and full text |
| Nothing to search | "No passages found. Extract text from a document, then search again." |
| Refused or failed | The server's safe message, and earlier passages are removed |
| No answer | "The search did not finish. Try again." for a lost connection, a proxy error, or a timeout |

Only the message line is announced to screen readers, not the passages. Questions, filenames, and passages are escaped and wrap.

## Steps

1. Save `before-tests.txt`.
2. Extract `search_passages` in `search.py` and add `document_filenames` in `db.py`.
3. Add the admin route and result template.
4. Add the form, script, and styles. Reuse `showOutcome` and `showMessage`.
5. Add route tests in `tests/test_admin_search.py`, a real database test in `tests/test_pgvector.py`, and Chromium tests in `browser_tests/test_admin_search_browser.py`.
6. Check the page at phone and desktop widths in light and dark themes.
7. Save `after-tests.txt`. Update `backend/README.md`, the architecture diagrams, and the roadmap status.

## Done when

| Requirement | Check |
|---|---|
| Ranked passages | With real pgvector and a mocked embedding, the admin route lists the closest passage first with its filename, document ID, chunk number, and distance |
| Empty results | An empty result shows its own message and no list |
| Loading | "Searching" is visible while a request is held open |
| Invalid questions | Blank and overlong questions send nothing from the page and get HTTP 400 from the route |
| Failure and retry | A server error, plain 502, refused connection, and timeout each show a safe message, and a second press succeeds |
| Order of responses | When an older search is released after a newer one, only the newer passages are shown |
| Cross-site protection | Foreign, missing, and `null` origins and a non-local host get 403 before the body is read; a real cross-site form in Chromium starts nothing |
| Shared function | Existing `POST /api/search` tests pass unedited |
| Safe, contained text | HTML in questions, filenames, and passages is shown as text; long unbroken text causes no horizontal overflow from 320 to 1280 pixels |
