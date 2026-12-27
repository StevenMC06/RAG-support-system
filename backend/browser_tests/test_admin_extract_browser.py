from collections.abc import Callable, Iterator
from threading import Event
from unittest.mock import Mock, patch

import pytest
from playwright.sync_api import Locator, Page, Request, Route, expect

from rag_backend.extract import ExtractError

RUNNING = "Extracting text. This can take several minutes."
UNKNOWN = "The extraction may still be running or may have finished."


@pytest.fixture
def extract_document(list_documents: Mock) -> Iterator[Mock]:
    done = list_documents.return_value[0]
    waiting = {**done, "id": 2, "filename": "manual.pdf", "status": "uploaded"}
    list_documents.return_value = [waiting, done]

    def extract(_document_id: int) -> dict:
        list_documents.return_value = [{**waiting, "status": "processed"}, done]
        return {"chunkCount": 12}

    with patch("rag_backend.admin.extract_document", side_effect=extract) as mock:
        mock.succeed = extract
        yield mock


@pytest.fixture
def posts(page: Page) -> list[Request]:
    sent: list[Request] = []
    page.on("request", lambda request: sent.append(request) if request.method == "POST" else None)
    return sent


def _open(page: Page, admin_url: str) -> tuple[Locator, Locator, Locator]:
    page.goto(admin_url)
    row = page.get_by_role("row").filter(has_text="manual.pdf")
    expect(row).to_contain_text("uploaded")
    return row, row.get_by_role("button"), page.locator("#extract-panel")


def test_progress_survives_a_list_refresh_and_blocks_duplicates(
    page: Page,
    admin_url: str,
    extract_document: Mock,
    list_documents: Mock,
    posts: list[Request],
) -> None:
    release = Event()

    def extract(document_id: int) -> dict:
        assert release.wait(10)
        return extract_document.succeed(document_id)

    extract_document.side_effect = extract
    row, button, panel = _open(page, admin_url)
    other = page.get_by_role("row").filter(has_text="guide.pdf").get_by_role("button")
    expect(panel).to_be_hidden()
    expect(other).to_have_text("Extract again")

    def expect_running() -> None:
        expect(panel).to_contain_text("manual.pdf")
        expect(panel).to_contain_text(RUNNING)
        expect(panel.locator("progress")).to_be_visible()
        expect(button).to_have_text("Extracting")
        expect(button).to_be_disabled()
        expect(other).to_have_text("Extract again")
        expect(other).to_be_disabled()

    button.press("Enter")
    try:
        expect_running()
        list_documents.return_value = [
            {**document, "fileSize": 4096} for document in list_documents.return_value
        ]
        page.get_by_role("button", name="Refresh").click()
        expect(row).to_contain_text("4.0 KB")
        expect_running()
        other.evaluate(
            """button => {
                button.disabled = false;
                button.form.requestSubmit(button);
            }"""
        )
        expect(panel).to_contain_text("manual.pdf")
        page.evaluate("document.activeElement.blur()")
    finally:
        release.set()

    expect(panel).to_contain_text("Extracted text into 12 chunks.")
    expect(panel.locator("progress")).to_be_hidden()
    expect(row).to_contain_text("processed")
    expect(button).to_have_text("Extract again")
    expect(button).to_be_enabled()
    expect(button).to_be_focused()
    expect(other).to_be_enabled()
    assert len(posts) == 1
    extract_document.assert_called_once_with(2)


def _bad_gateway(route: Route) -> None:
    route.fulfill(status=502, content_type="text/plain", body="Bad Gateway")


def _connection_refused(route: Route) -> None:
    route.abort("connectionrefused")


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (_bad_gateway, UNKNOWN),
        (_connection_refused, UNKNOWN),
        (ExtractError("Unable to create embeddings", 502), "Unable to create embeddings."),
        (
            ExtractError("Document extraction already in progress", 409),
            "Document extraction already in progress.",
        ),
        (RuntimeError("private-host refused"), UNKNOWN),
    ],
    ids=["plain-502", "connection-refused", "embeddings-failed", "busy", "unexpected-error"],
)
def test_failed_extraction_can_be_retried(
    page: Page,
    admin_url: str,
    extract_document: Mock,
    failure: Callable[[Route], None] | Exception,
    message: str,
) -> None:
    row, button, panel = _open(page, admin_url)
    if isinstance(failure, Exception):
        extract_document.side_effect = failure
    else:
        page.route("**/admin/documents/2/extract", failure)
    button.press("Enter")

    expect(panel.locator(".message-error")).to_contain_text(message)
    expect(panel).to_contain_text("manual.pdf")
    expect(panel).not_to_contain_text("Bad Gateway")
    expect(panel).not_to_contain_text("private-host")
    expect(panel.locator("progress")).to_be_hidden()
    expect(row).to_contain_text("uploaded")
    expect(button).to_have_text("Extract")
    expect(button).to_be_enabled()
    expect(button).to_be_focused()

    page.unroute_all()
    extract_document.side_effect = extract_document.succeed
    button.press("Enter")
    expect(panel).to_contain_text("Extracted text into 12 chunks.")
    expect(row).to_contain_text("processed")


def test_timeout_says_the_outcome_is_unknown(
    page: Page, admin_url: str, extract_document: Mock
) -> None:
    release = Event()
    extract_document.side_effect = lambda _id: release.wait(10) and {"chunkCount": 1}
    _row, button, panel = _open(page, admin_url)
    page.evaluate(
        """() => document.addEventListener("htmx:beforeSend", (event) => {
            window.extractTimeout = event.detail.xhr.timeout;
            event.detail.xhr.timeout = 200;
        }, { once: true })"""
    )
    button.click()
    try:
        expect(panel).to_contain_text(UNKNOWN)
        expect(button).to_be_enabled()
    finally:
        release.set()
    assert page.evaluate("window.extractTimeout") == 420000


def test_form_on_another_site_cannot_start_extraction(
    page: Page, admin_url: str, extract_document: Mock
) -> None:
    target = f"{admin_url}/documents/2/extract"
    page.route(
        "http://evil.example/",
        lambda route: route.fulfill(
            content_type="text/html", body=f'<form method="post" action="{target}"></form>'
        ),
    )
    page.goto("http://evil.example/")
    with page.expect_response(target) as response:
        page.locator("form").evaluate("form => form.submit()")
    assert response.value.request.headers["origin"] == "http://evil.example"
    assert response.value.status == 403
    extract_document.assert_not_called()


@pytest.mark.parametrize("width", [320, 640, 799, 800, 1280])
def test_extract_buttons_stay_inside_the_list(
    page: Page, admin_url: str, extract_document: Mock, list_documents: Mock, width: int
) -> None:
    document = list_documents.return_value[1]
    list_documents.return_value = [
        {**document, "id": 123456, "filename": "A" * 120 + ".pdf", "fileSize": 1023 * 1024}
    ]
    page.set_viewport_size({"width": width, "height": 740})
    page.goto(admin_url)
    button = page.get_by_role("button", name="Extract again").bounding_box()
    panel = page.locator("#documents").bounding_box()
    assert button["x"] >= panel["x"]
    assert button["x"] + button["width"] <= panel["x"] + panel["width"]


@pytest.mark.parametrize("path", ["/api/extract", "/api/search", "/api/chat"])
def test_json_form_on_another_site_cannot_use_the_api(
    page: Page, admin_url: str, path: str
) -> None:
    target = admin_url.removesuffix("/admin") + path
    page.route(
        "http://evil.example/",
        lambda route: route.fulfill(
            content_type="text/html",
            body=f"""<form method="post" enctype="text/plain" action="{target}">
              <input name='{{"documentId":2,"question":"refunds","x":"' value='"}}'></form>""",
        ),
    )
    page.goto("http://evil.example/")
    with patch("rag_backend.extract.extract_document") as extract, patch(
        "rag_backend.search.retrieve_chunks"
    ) as search, patch("rag_backend.chat.retrieve_chunks") as chat:
        with page.expect_response(target) as response:
            page.locator("form").evaluate("form => form.submit()")
        assert response.value.status == 403
    for work in (extract, search, chat):
        work.assert_not_called()
