import json
from collections.abc import Callable, Iterator
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from playwright.sync_api import Page, Request, Route, expect

INTERRUPTED = "The answer was interrupted. Please try again."
STOPPED = "Stopped. The answer is incomplete."
MATCH = {"id": 1, "documentId": 4, "chunkIndex": 3, "content": "Vacation is 15 days.", "distance": 0.04}


def _chunk(text: str | None, finish: str | None = None) -> SimpleNamespace:
    choice = SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=finish)
    return SimpleNamespace(id="chat-1", usage=None, choices=[choice])


class ModelStream:
    def __init__(self, *steps: str | Event | Exception) -> None:
        self.steps = steps
        self.closed = Event()

    def __iter__(self) -> Iterator[SimpleNamespace]:
        for step in self.steps:
            if isinstance(step, Event):
                assert step.wait(10)
            elif isinstance(step, Exception):
                raise step
            else:
                yield _chunk(step)
        yield _chunk(None, "stop")

    def close(self) -> None:
        self.closed.set()


class AnswerPanel:
    def __init__(self, page: Page, url: str) -> None:
        page.goto(url)
        self.question = page.get_by_label("Ask about your documents")
        self.submit = page.locator("#answer-submit")
        self.stop = page.get_by_role("button", name="Stop")
        self.message = page.locator("#answer-message")
        self.answer = page.locator("#answer")
        self.heading = page.locator("#answer-heading")
        self.text = page.locator("#answer-text")
        self.sources = page.locator("#answer-sources")

    def ask(self, question: str = "How much vacation?") -> None:
        self.question.fill(question)
        self.submit.click()

    def expect_idle(self) -> None:
        expect(self.submit).to_have_text("Ask Question")
        expect(self.submit).to_be_enabled()
        expect(self.stop).to_be_hidden()


@pytest.fixture
def retrieve(list_documents: Mock) -> Iterator[Mock]:
    with patch("rag_backend.chat.retrieve_chunks", return_value=[MATCH]) as mock:
        yield mock


@pytest.fixture
def model(retrieve: Mock) -> Iterator[Mock]:
    with patch("rag_backend.chat._client") as client:
        create = client.return_value.chat.completions.create
        create.side_effect = lambda **_: ModelStream("15 days ", "[Source 4:3].")
        yield create


@pytest.fixture
def posts(page: Page) -> list[Request]:
    sent: list[Request] = []
    page.on("request", lambda request: sent.append(request) if request.method == "POST" else None)
    return sent


@pytest.fixture
def panel(page: Page, admin_url: str, model: Mock) -> AnswerPanel:
    return AnswerPanel(page, admin_url)


def test_answer_streams_with_its_sources(
    panel: AnswerPanel, retrieve: Mock, model: Mock, posts: list[Request]
) -> None:
    searching, answering = Event(), Event()
    retrieve.side_effect = lambda *_: searching.wait(10) and [MATCH]
    stream = ModelStream("15 days ", answering, "[Source 4:3].")
    model.side_effect = lambda **_: stream

    expect(panel.submit).to_be_disabled()
    panel.question.fill("   ")
    expect(panel.submit).to_be_disabled()
    panel.ask("  How much vacation?  ")
    try:
        expect(panel.submit).to_have_text("Searching...")
        expect(panel.submit).to_be_disabled()
        expect(panel.stop).to_be_visible()
        expect(panel.answer).to_be_hidden()
        panel.question.evaluate("field => field.form.requestSubmit()")
        searching.set()

        expect(panel.text).to_have_text("15 days")
        expect(panel.submit).to_have_text("Answering...")
        expect(panel.stop).to_be_visible()
        expect(panel.sources).to_contain_text("Document 4, Chunk 3 — Distance: 0.040")
    finally:
        searching.set()
        answering.set()

    expect(panel.text).to_have_text("15 days [Source 4:3].")
    expect(panel.heading).to_have_text("Answer")
    expect(panel.message).to_be_empty()
    panel.expect_idle()
    expect(panel.submit).to_be_focused()
    (request,) = posts
    assert request.url.endswith("/api/chat")
    assert request.post_data_json == {"question": "How much vacation?"}


def test_no_extracted_documents_gives_the_fallback_without_sources(
    panel: AnswerPanel, retrieve: Mock, model: Mock
) -> None:
    retrieve.return_value = []
    panel.ask()
    expect(panel.text).to_have_text("No relevant document content is available.")
    expect(panel.heading).to_have_text("Answer")
    expect(panel.sources).to_be_hidden()
    model.assert_not_called()


def test_stop_while_answering_keeps_partial_text_and_closes_the_model(
    panel: AnswerPanel, model: Mock
) -> None:
    release = Event()
    stream = ModelStream("15 days", release, " late text")
    model.side_effect = lambda **_: stream
    panel.ask()
    try:
        expect(panel.text).to_have_text("15 days")
        panel.stop.click()
        expect(panel.message).to_have_text(STOPPED)
        expect(panel.heading).to_have_text("Answer (incomplete)")
        expect(panel.text).to_have_text("15 days")
        expect(panel.sources).to_be_visible()
        panel.expect_idle()
        expect(panel.submit).to_be_focused()
        assert stream.closed.wait(5)
    finally:
        release.set()

    model.side_effect = lambda **_: ModelStream("Complete answer")
    panel.submit.click()
    expect(panel.text).to_have_text("Complete answer")
    expect(panel.heading).to_have_text("Answer")
    expect(panel.message).to_be_empty()


def test_stop_while_searching_never_starts_the_model(
    page: Page, panel: AnswerPanel, retrieve: Mock, model: Mock
) -> None:
    started, release, finished = Event(), Event(), Event()

    def search(*_args) -> list[dict]:
        started.set()
        assert release.wait(10)
        finished.set()
        return [MATCH]

    retrieve.side_effect = search
    panel.ask()
    try:
        assert started.wait(5)
        panel.stop.click()
        expect(panel.message).to_have_text(STOPPED)
        expect(panel.answer).to_be_hidden()
        panel.expect_idle()
        page.wait_for_timeout(200)
    finally:
        release.set()
    assert finished.wait(5)
    page.wait_for_timeout(200)
    model.assert_not_called()


def _bad_gateway(route: Route) -> None:
    route.fulfill(status=502, content_type="text/plain", body="Bad Gateway")


def _proxy_page(route: Route) -> None:
    route.fulfill(status=200, content_type="text/html", body="<p>Proxy login</p>")


def _connection_refused(route: Route) -> None:
    route.abort("connectionrefused")


@pytest.mark.parametrize(
    "failure",
    [_bad_gateway, _proxy_page, _connection_refused, RuntimeError("private-host refused")],
    ids=["plain-502", "proxy-page", "connection-refused", "search-error"],
)
def test_failure_before_any_text_can_be_retried(
    page: Page,
    panel: AnswerPanel,
    retrieve: Mock,
    failure: Callable[[Route], None] | Exception,
) -> None:
    if isinstance(failure, Exception):
        retrieve.side_effect = failure
    else:
        page.route("**/api/chat", failure)
    panel.ask()
    expect(panel.message).to_have_text(INTERRUPTED)
    expect(panel.answer).to_be_hidden()
    expect(panel.question).to_have_value("How much vacation?")
    panel.expect_idle()

    page.unroute_all()
    retrieve.side_effect = None
    panel.submit.click()
    expect(panel.text).to_have_text("15 days [Source 4:3].")
    expect(panel.message).to_be_empty()


def test_model_failure_keeps_partial_text_and_hides_details(
    panel: AnswerPanel, model: Mock
) -> None:
    model.side_effect = lambda **_: ModelStream("15 days", RuntimeError("private-host refused"))
    panel.ask()
    expect(panel.message).to_have_text(INTERRUPTED)
    expect(panel.heading).to_have_text("Answer (incomplete)")
    expect(panel.text).to_have_text("15 days")
    expect(panel.sources).to_be_visible()
    panel.expect_idle()


def test_stream_that_ends_early_is_incomplete(page: Page, panel: AnswerPanel) -> None:
    page.route(
        "**/api/chat",
        lambda route: route.fulfill(
            content_type="text/event-stream",
            body='event: delta\ndata: {"type":"delta","text":"Partial"}\n\n',
        ),
    )
    panel.ask()
    expect(panel.text).to_have_text("Partial")
    expect(panel.heading).to_have_text("Answer (incomplete)")
    expect(panel.message).to_have_text(INTERRUPTED)


@pytest.mark.parametrize("width", [320, 640, 1280])
def test_long_and_marked_up_answers_stay_inside_the_page(
    page: Page, panel: AnswerPanel, model: Mock, width: int
) -> None:
    markup = "<img src=x onerror=\"document.title='changed'\">"
    model.side_effect = lambda **_: ModelStream(markup, "A" * 3000)
    page.set_viewport_size({"width": width, "height": 740})
    panel.ask()
    panel.expect_idle()
    expect(panel.text).to_contain_text(markup + "A" * 3000)
    expect(panel.answer.locator("img")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    assert panel.text.evaluate("node => node.scrollWidth <= node.clientWidth")


SOURCES = '{"type":"sources","citations":[{"documentId":1,"chunkIndex":0,"distance":0.2}]}'
PARSE = """async ([bytes, size]) => {
    const stream = new ReadableStream({
        start(controller) {
            for (let i = 0; i < bytes.length; i += size) {
                controller.enqueue(Uint8Array.from(bytes.slice(i, i + size)));
            }
            controller.close();
        },
    });
    const events = [];
    try {
        await consumeChatStream(stream, (event) => events.push(event));
        return { events, failed: false, locked: stream.locked };
    } catch {
        return { events, failed: true, locked: stream.locked };
    }
}"""


@pytest.mark.parametrize("size", [1, 7, 10_000])
@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"], ids=["lf", "crlf", "cr"])
def test_parser_accepts_any_chunking_and_line_ending(
    page: Page, panel: AnswerPanel, newline: str, size: int
) -> None:
    text = (
        f": keepalive\nevent: sources\ndata: {SOURCES}\n\n"
        'event: delta\ndata: {"type":"delta",\ndata: "text":"Hi 🌍 café"}\n\n'
        'event: done\ndata: {"type":"done"}\n\n'
    ).replace("\n", newline)
    result = page.evaluate(PARSE, [list(text.encode()), size])
    assert result == {
        "events": [json.loads(SOURCES), {"type": "delta", "text": "Hi 🌍 café"}, {"type": "done"}],
        "failed": False,
        "locked": False,
    }


@pytest.mark.parametrize(
    "text",
    [
        b'event: delta\ndata: {"type":"delta","text":"partial"}\n\n',
        b'event: done\ndata: {"type":"done"}',
        b"event: delta\ndata: malformed\n\n",
        b'event: delta\ndata: {"type":"done"}\n\n',
        b'event: unknown\ndata: {"type":"unknown"}\n\n',
        b'event: sources\ndata: {"type":"sources","citations":[{"documentId":1}]}\n\n',
        b'event: error\ndata: {"type":"error","message":"private"}\n\nevent: done\ndata: {"type":"done"}\n\n',
        b'\xffevent: done\ndata: {"type":"done"}\n\n',
    ],
    ids=["early-end", "unfinished-done", "bad-json", "wrong-name", "unknown", "bad-source", "error", "bad-utf8"],
)
def test_parser_rejects_incomplete_or_malformed_streams(
    page: Page, panel: AnswerPanel, text: bytes
) -> None:
    result = page.evaluate(PARSE, [list(text), 10_000])
    assert result["failed"]
    assert not result["locked"]
    assert {"type": "done"} not in result["events"]
    assert "private" not in json.dumps(result)
