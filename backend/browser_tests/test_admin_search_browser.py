from collections.abc import Callable, Iterator
from threading import Event
from unittest.mock import Mock, patch

import pytest
from playwright.sync_api import Locator, Page, Request, Route, expect

UNFINISHED = "The search did not finish. Try again."


def _chunk(content: str, distance: float = 0.25) -> dict:
    return {"id": 1, "documentId": 1, "chunkIndex": 3, "content": content, "distance": distance}


@pytest.fixture
def retrieve(list_documents: Mock) -> Iterator[Mock]:
    def answer(question: str, *_args) -> list[dict]:
        return [_chunk(f"Closest to {question}"), _chunk("Further away", 0.5)]

    with patch("rag_backend.search.retrieve_chunks", side_effect=answer) as mock, patch(
        "rag_backend.db.document_filenames", return_value={1: "guide.pdf"}
    ) as filenames:
        mock.succeed = answer
        mock.filenames = filenames
        yield mock


@pytest.fixture
def posts(page: Page) -> list[Request]:
    sent: list[Request] = []
    page.on("request", lambda request: sent.append(request) if request.method == "POST" else None)
    return sent


def _open(page: Page, admin_url: str) -> tuple[Locator, Locator, Locator]:
    page.goto(admin_url)
    expect(page.get_by_role("cell", name="guide.pdf")).to_be_visible()
    return page.get_by_label("Question"), page.locator("#search-message"), page.locator("#search-results")


def test_search_shows_loading_then_ranked_passages(
    page: Page, admin_url: str, retrieve: Mock
) -> None:
    release = Event()

    def answer(question: str, *_args) -> list[dict]:
        assert release.wait(10)
        return retrieve.succeed(question)

    question, message, results = _open(page, admin_url)
    page.get_by_role("link", name="Go to search").press("Enter")
    expect(question).to_be_focused()
    question.fill("refunds")
    question.press("Enter")
    expect(message).to_have_text("2 passages, closest first")

    retrieve.side_effect = answer
    question.fill("returns")
    question.press("Enter")
    try:
        expect(message).to_have_text("Searching")
        expect(results).to_have_attribute("aria-busy", "true")
        expect(results).to_have_css("opacity", "0.5")
    finally:
        release.set()

    expect(message).to_have_text("2 passages, closest first")
    expect(results).not_to_have_attribute("aria-busy", "true")
    passages = results.get_by_role("listitem")
    expect(passages).to_have_count(2)
    for text in ("1.", "guide.pdf", "Document 1", "Chunk 3", "Distance 0.2500", "Closest to returns"):
        expect(passages.first).to_contain_text(text)
    expect(passages.last).to_contain_text("Distance 0.5000")
    expect(question).to_have_value("returns")
    expect(question).to_be_focused()


def test_older_response_cannot_replace_a_newer_one(
    page: Page, admin_url: str, retrieve: Mock
) -> None:
    release, started, finished = Event(), Event(), Event()

    def answer(question: str, *_args) -> list[dict]:
        if question == "older":
            started.set()
            assert release.wait(10)
            finished.set()
        return retrieve.succeed(question)

    retrieve.side_effect = answer
    question, message, results = _open(page, admin_url)
    question.fill("older")
    question.press("Enter")
    try:
        expect(message).to_have_text("Searching")
        assert started.wait(5)
        question.fill("newer")
        question.press("Enter")
        expect(results).to_contain_text("Closest to newer")
    finally:
        release.set()
    assert finished.wait(5)
    page.wait_for_timeout(300)
    expect(results).to_contain_text("Closest to newer")
    expect(results).not_to_contain_text("older")
    expect(message).to_have_text("2 passages, closest first")


def test_invalid_questions_are_refused_without_a_request(
    page: Page, admin_url: str, retrieve: Mock, posts: list[Request]
) -> None:
    question, message, results = _open(page, admin_url)
    question.fill("refunds")
    question.press("Enter")
    expect(results).to_contain_text("Closest to refunds")

    for value, problem in (
        ("   ", "Enter a question."),
        ("a" * 2001, "The question is longer than 2000 characters."),
        ("😀" * 1001, "The question is longer than 2000 characters."),
    ):
        question.fill(value)
        page.get_by_role("button", name="Search").click()
        expect(message.locator(".message-error")).to_have_text(problem)
        expect(question).to_be_focused()
        expect(results).to_contain_text("Closest to refunds")
    assert len(posts) == 1


def test_invalid_question_during_a_search_ends_loading(
    page: Page, admin_url: str, retrieve: Mock
) -> None:
    release = Event()
    retrieve.side_effect = lambda *_args: release.wait(10) and [_chunk("late passage")]
    question, message, results = _open(page, admin_url)
    question.fill("refunds")
    question.press("Enter")
    try:
        expect(message).to_have_text("Searching")
        question.fill("")
        question.press("Enter")
        expect(message).to_have_text("Enter a question.")
        expect(results).not_to_have_attribute("aria-busy", "true")
    finally:
        release.set()
    page.wait_for_timeout(300)
    expect(message).to_have_text("Enter a question.")
    expect(results).to_be_empty()


def test_empty_results_say_what_to_do(page: Page, admin_url: str, retrieve: Mock) -> None:
    question, message, results = _open(page, admin_url)
    retrieve.side_effect = None
    retrieve.return_value = []
    question.fill("refunds")
    question.press("Enter")
    expect(message).to_have_text("No passages found. Extract text from a document, then search again.")
    expect(results.get_by_role("listitem")).to_have_count(0)


def _bad_gateway(route: Route) -> None:
    route.fulfill(status=502, content_type="text/plain", body="Bad Gateway")


def _foreign_page(route: Route) -> None:
    route.fulfill(status=200, content_type="text/html", body="<p>Proxy login</p>")


def _connection_refused(route: Route) -> None:
    route.abort("connectionrefused")


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (_bad_gateway, UNFINISHED),
        (_foreign_page, UNFINISHED),
        (_connection_refused, UNFINISHED),
        (RuntimeError("private-host refused"), "Search failed."),
    ],
    ids=["plain-502", "unmarked-200", "connection-refused", "server-error"],
)
def test_failed_search_removes_old_passages_and_can_be_retried(
    page: Page,
    admin_url: str,
    retrieve: Mock,
    failure: Callable[[Route], None] | Exception,
    expected: str,
) -> None:
    question, message, results = _open(page, admin_url)
    question.fill("refunds")
    question.press("Enter")
    expect(results).to_contain_text("Closest to refunds")

    if isinstance(failure, Exception):
        retrieve.side_effect = failure
    else:
        page.route("**/admin/search", failure)
    question.fill("returns")
    question.press("Enter")
    expect(message.locator(".message-error")).to_have_text(expected)
    expect(results).to_be_empty()
    expect(results).not_to_have_attribute("aria-busy", "true")
    expect(question).to_have_value("returns")

    page.unroute_all()
    retrieve.side_effect = retrieve.succeed
    page.get_by_role("button", name="Search").click()
    expect(results).to_contain_text("Closest to returns")
    expect(message.locator(".message-error")).to_have_count(0)


def test_timeout_ends_the_search(page: Page, admin_url: str, retrieve: Mock) -> None:
    release = Event()
    retrieve.side_effect = lambda *_args: release.wait(10) and [_chunk("late passage")]
    question, message, results = _open(page, admin_url)
    page.evaluate(
        """() => document.addEventListener("htmx:beforeSend", (event) => {
            window.searchTimeout = event.detail.xhr.timeout;
            event.detail.xhr.timeout = 200;
        }, { once: true })"""
    )
    question.fill("refunds")
    question.press("Enter")
    try:
        expect(message).to_have_text(UNFINISHED)
    finally:
        release.set()
    page.wait_for_timeout(300)
    expect(results).to_be_empty()
    assert page.evaluate("window.searchTimeout") == 60000


def test_form_on_another_site_cannot_search(page: Page, admin_url: str, retrieve: Mock) -> None:
    target = f"{admin_url}/search"
    page.route(
        "http://evil.example/",
        lambda route: route.fulfill(
            content_type="text/html",
            body=f'<form method="post" action="{target}"><input name="question" value="refunds"></form>',
        ),
    )
    page.goto("http://evil.example/")
    with page.expect_response(target) as response:
        page.locator("form").evaluate("form => form.submit()")
    assert response.value.request.headers["origin"] == "http://evil.example"
    assert response.value.status == 403
    retrieve.assert_not_called()


@pytest.mark.parametrize("width", [320, 640, 800, 1280])
def test_long_and_marked_up_text_stays_inside_the_page(
    page: Page, admin_url: str, retrieve: Mock, width: int
) -> None:
    markup = "<img src=x onerror=\"document.title='changed'\">"
    retrieve.side_effect = None
    retrieve.return_value = [_chunk(markup + "P" * 3000)]
    retrieve.filenames.return_value = {1: markup + "F" * 250 + ".pdf"}
    page.set_viewport_size({"width": width, "height": 740})
    question, message, results = _open(page, admin_url)
    question.fill(markup + "Q" * 1900)
    question.press("Enter")
    expect(message).to_have_text("1 passage, closest first")
    expect(results.locator(".passage-text")).to_contain_text(markup)
    expect(results.locator(".passage-name")).to_contain_text(markup)
    expect(results.locator(".search-asked")).to_contain_text(markup)
    expect(results.locator("img")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    clipped = results.locator("p, span").evaluate_all(
        "nodes => nodes.filter(node => node.scrollWidth > node.clientWidth + 1 && node.clientWidth).length"
    )
    assert clipped == 0
