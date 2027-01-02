# Phase 5 plan: Answers

Scope: the answers row in [ROADMAP.md](../../ROADMAP.md). This is a port of the question and answer part of `app/page.tsx` and `lib/chat-stream-client.ts`. It adds no features and changes no API.

## Goal

An admin can ask a question on `/admin`, watch the answer arrive, see its sources, stop it, and tell when it is incomplete.

## Decisions

| Topic | Decision |
|---|---|
| Route | The page calls the existing `POST /api/chat` with `Accept: text/event-stream`, as `app/page.tsx` does. There is no new admin route, so no Python code changes. |
| Roadmap rule | `/admin` routes normally return HTML. This is an exception: a second streaming route would copy the disconnect handling in `chat.py`, and htmx does not stream without an extension. |
| Cross-site protection | `POST /api/chat` already refuses a foreign `Origin`, and browsers send `Origin` on every POST. |
| Script | `static/answers.js` ports `consumeChatStream` with the same parsing rules and the page's ask, Stop, and error behavior. |
| Error display | As in the MVP, every failure shows one fixed message. Server text is never displayed. |
| Question field | A separate field from Search, with the MVP's placeholder, 4 rows, and `maxlength` of 2000. |
| One at a time | The button is disabled while an answer is active, as in the MVP. |
| Position | Below Search. |

Two parts of the MVP are not ported:

- The JSON response branch. This page is served by the same service as the route, which always streams when asked. Any other content type counts as an interrupted answer.
- The `browser.chat` timing messages in the developer console. They are a measurement tool, not part of the screen.

## Screen states

| State | What the user sees |
|---|---|
| Ready | The question field and "Ask Question", disabled while the question is blank |
| Searching | "Searching...", Stop, and no earlier answer |
| Answering | "Answering...", Stop, the text so far, and the sources |
| Complete | "Answer", the full text, and "Retrieved Sources" with document, chunk, and distance to 3 decimals |
| No extracted documents | "No relevant document content is available." with no sources |
| Stopped | "Stopped. The answer is incomplete." and any partial text under "Answer (incomplete)" |
| Interrupted | "The answer was interrupted. Please try again." and any partial text under "Answer (incomplete)" |

An answer is complete only after the `done` event. The question stays in the field, so asking again retries. Stop closes the connection, which makes the server close the model stream. Embedding and database work that already started can still finish.

Messages are announced to screen readers through a polite live region. Answers are shown as plain text and wrap.

## Steps

1. Save `before-tests.txt`.
2. Add the form and answer area to the page, and port the script.
3. Add Chromium tests in `browser_tests/test_admin_answers_browser.py`. They use the real `/api/chat` route with mocked retrieval and a mocked model stream. Port the parser cases from `lib/chat-stream-client.test.ts`.
4. Check the page at phone and desktop widths in light and dark themes.
5. Save `after-tests.txt`. Update `backend/README.md`, the architecture diagrams, and the roadmap status.

## Done when

| Requirement | Check |
|---|---|
| Streaming | The first text is visible while the model stream is still held open |
| Citations | Each source shows its document, chunk, and distance |
| Stop | Stop while searching never starts the model; Stop while answering closes the model stream and keeps the partial text |
| Interrupted answers | A model failure, a dropped stream, a plain 502, and a refused connection each show the fixed message without server text, and asking again succeeds |
| Parser | The TypeScript parser cases pass against the ported parser |
| Existing API | `chat.py` is unchanged and its tests pass unedited |
| Safe, contained text | HTML in an answer is shown as text; long unbroken text causes no horizontal overflow from 320 to 1280 pixels |
