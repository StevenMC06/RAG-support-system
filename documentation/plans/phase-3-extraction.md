# Phase 3 plan: Extraction

Scope: the extraction row in [ROADMAP.md](../../ROADMAP.md). Search, answers, and authentication are not part of this phase.

## Goal

An admin can start text extraction for a document on `/admin`, see that it is running, see what happened, and see the new status in the list without reloading the page.

## Decisions

| Topic | Decision |
|---|---|
| Route | `POST /admin/documents/{document_id}/extract` returns HTML. It has no body. |
| Shared code | Move the work of `_extract_sync` into `extract_document(document_id)`, which returns the counts or raises `ExtractError(message, status)`. `POST /api/extract` keeps its own JSON body checks. Both routes call the same function. |
| Existing API | `POST /api/extract` keeps its status codes, messages, and accepted requests, except for the cross-site refusal below. The existing extraction tests must pass unedited. |
| Cross-site protection | The admin route requires `is_same_origin`, as admin uploads do, and answers HTTP 403 before any work starts. |
| Which documents | Every document has a button: "Extract", or "Extract again" once it is processed. Extracting again replaces the stored chunks, as the API already does. |
| One at a time | The page runs one extraction at a time and disables every Extract button until it ends. |
| Duplicates elsewhere | A second tab or an API client is stopped by the existing advisory lock, which gives HTTP 409. The lock is taken after the PDF is downloaded and read, so a duplicate can repeat those steps but never creates embeddings or writes chunks at the same time. |
| Request owner | One form above the list sends every extraction request. The buttons in the rows submit that form. A list refresh replaces the rows, so a request owned by a row would lose its result. |
| Progress | The form shows the filename, a message, and a moving bar. It stays at the top of the window while the list scrolls. The bar shows activity, not a percentage, because the server does not report steps. |
| Time limit | 7 minutes: 5 for the database transaction, 1 for reading the PDF, and 1 for the download. The page-wide limit is 15 seconds. |
| Error display | The page shows a server message only when the response carries `X-Admin-Fragment`, as in phase 2. |
| Unknown outcome | After a lost connection, a proxy error, or a timeout, the server may still be working or may have finished. The message says so and asks the user to refresh the list before trying again. |
| Narrow windows | The list becomes cards below 800 pixels instead of 640, because the added button column does not fit in the table below about 720. |
| List refresh | A successful response sends `HX-Trigger: documents-changed`. |

Reloading the page during an extraction loses the progress message, because the running state is held by the page. The extraction continues on the server, and starting it again gives the 409 message.

## Cross-site requests to the JSON API

The Python `POST /api/extract`, `/api/search`, and `/api/chat` accept any body that parses as JSON, whatever its content type. A form on another site can send such a body, so it could start OpenAI work without being able to read the answer.

These routes now follow `POST /api/upload`: when `Origin` is present and `is_same_origin` is false, they answer HTTP 403 with `{ success: false, message: "Cross-site requests are not allowed" }` before reading the body. Clients that send no `Origin` are unaffected. Refused search and chat requests keep their `X-Request-ID` header and timing event.

This is an approved exception to the roadmap rule that existing API behavior does not change. It covers the Python routes only.

## Screen states

| State | What the user sees |
|---|---|
| Ready | Extract or Extract again in each row |
| Extracting | Filename, "Extracting text. This can take several minutes.", and a moving bar. The row's button says "Extracting", and all Extract buttons are disabled, also after a list refresh |
| Extracted | "Extracted text into 12 chunks.", and the row says `processed` |
| Refused or failed | The server's safe message, buttons enabled again, focus on the same button |
| Already running elsewhere | "Document extraction already in progress." |
| Unknown | "The result did not arrive. The extraction may still be running or may have finished. Refresh the list before trying again." |

Messages are announced to screen readers through a polite live region. Filenames are escaped and wrap.

## Steps

1. Save `before-tests.txt`.
2. Extract `extract_document` in `extract.py`.
3. Add the admin route in `admin.py`.
4. Add the form, row buttons, script, and styles. Share the upload form's result handling instead of copying it.
5. Add route tests in `tests/test_admin_extract.py`, a real lock test in `tests/test_pgvector.py`, and Chromium tests in `browser_tests/test_admin_extract_browser.py`.
6. Check the page at phone and desktop widths in light and dark themes.
7. Save `after-tests.txt`. Update `backend/README.md`, the architecture diagrams, and the roadmap status.

## Done when

| Requirement | Check |
|---|---|
| Progress | The filename, message, and bar are visible while a request is held open, and remain after a list refresh |
| Duplicate prevention | A second submit from the page sends nothing; with the real advisory lock held, the admin route answers 409 and the document is unchanged |
| Status update | The row changes from `uploaded` to `processed` without pressing Refresh |
| Failure and retry | Every `ExtractError` shows its message without private details, and a second press succeeds |
| Layout | Extract buttons stay inside the list from 320 to 1280 pixels |
| Unknown outcome | Plain 502, refused connection, and timeout each show the unknown message |
| Cross-site protection | Foreign, missing, and `null` origins and a non-local host get 403 and no extraction starts; a real cross-site form in Chromium starts nothing |
| Cross-site API requests | Foreign, `null`, and other-port origins and a non-local host get 403 from extract, search, and chat (JSON and streaming) before the body is read, with no S3, database, or OpenAI call; same-origin requests and requests without `Origin` still work |
