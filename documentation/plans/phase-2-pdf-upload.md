# Phase 2 plan: PDF upload

Scope: the PDF upload row in [ROADMAP.md](../../ROADMAP.md). Extraction, search, and authentication are not part of this phase.

## Goal

An admin can choose a PDF on `/admin`, upload it, see what happened, and see the new document in the list without reloading the page.

## Decisions

| Topic | Decision |
|---|---|
| Route | `POST /admin/documents` returns HTML. `GET /admin/documents` stays the list. |
| Shared code | Move the body of `post_upload` into `receive_upload(request)`, which returns the stored document or raises `UploadError(message, status)`. The JSON route and the admin route both call it. |
| Existing API | `POST /api/upload` keeps its status codes, messages, and accepted requests, except for the cross-site refusal below. The existing upload tests must pass unedited. |
| Validation | The server rules are unchanged: one `document` part, type `application/pdf`, at most 10 MB. The page checks the same rules first, so a rejected file is never sent. The page gets the size limit from `MAX_FILE_SIZE`. |
| File content | Not inspected, as in the existing API. A file that only claims to be a PDF is stored, and extraction reports it later. |
| Error display | The page shows a server message only when the response carries `X-Admin-Fragment`. Any other failure shows the page's own message, as in phase 1. |
| Unknown outcome | After a lost connection, a proxy error, or a timeout, the PDF may already be stored. The message says so and asks the user to refresh the list before trying again. |
| Time limit | 120 seconds for uploads. The page-wide limit of 15 seconds is too short for 10 MB on a slow link. |
| List refresh | A successful response sends `HX-Trigger: documents-changed`, and the list reloads on that event. List requests share one queue, so an older response cannot replace a newer list. |

## Cross-site request protection

There is no login or session, so a token would have nothing to be tied to. `POST /admin/documents` instead requires both of these before it reads the body:

1. The `Host` name is `localhost`, `127.0.0.1`, or `[::1]`. This stops a hostile domain that has been pointed at the local machine (DNS rebinding), where `Origin` and `Host` would otherwise match.
2. `Origin` equals the scheme and `Host` of the request. Browsers send `Origin` on every POST and page scripts cannot change it. Another port on localhost is a different origin and is refused.

A missing or `null` `Origin` is refused. The answer is HTTP 403 and nothing is stored. `HX-Request` is not used as proof.

`POST /api/upload` applies the same check when `Origin` is present and answers `{ success: false, error: "Cross-site uploads are not allowed" }`. Clients that send no `Origin`, such as `curl`, are unaffected. This is an approved exception to the roadmap rule that existing API behavior does not change. It covers the Python route only.

## Screen states

| State | What the user sees |
|---|---|
| Ready | File field, "PDF, up to 10 MB", Upload button |
| Rejected on the page | Message under the form, focus on the file field, no request |
| Uploading | "Uploading <name>", field and button disabled |
| Stored | "Uploaded <name>", field cleared, list reloaded, focus on Upload |
| Refused or failed | Message under the form, file kept so Upload can be pressed again |

Messages are announced to screen readers through a polite live region. Filenames are escaped and wrap.

## Steps

1. Save `before-tests.txt`.
2. Extract `receive_upload` in `upload.py`.
3. Add the origin check and `POST /admin/documents` in `admin.py`.
4. Add the form, result fragment, script, and styles.
5. Add route tests in `tests/test_admin_upload.py` and Chromium tests in `browser_tests/test_admin_upload_browser.py`.
6. Check the page at phone and desktop widths in light and dark themes.
7. Save `after-tests.txt`. Update `backend/README.md`, the architecture diagram, and the roadmap status.

## Done when

| Requirement | Check |
|---|---|
| Validation | Missing file, wrong type, and oversized file are refused by the page and by the server, and nothing is stored |
| Loading | Controls are disabled and the filename is shown while a request is held open; a second submit sends nothing |
| Errors | Storage failure, plain 502, and refused connection each show a safe message, and a retry succeeds |
| List refresh | The new document appears without pressing Refresh |
| Cross-site protection | Foreign, missing, `null`, and other-port origins and a non-local host get 403 before the body is read; a real cross-site form in Chromium stores nothing through either upload route |
