from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

import pytest
from playwright.sync_api import Locator, Page, Request, Route, expect

from rag_backend.upload import MAX_FILE_SIZE

PDF = {"name": "manual.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4"}
UNFINISHED = "The upload did not finish, but the PDF may have been saved."


@pytest.fixture
def upload_pdf(list_documents: Mock) -> Iterator[Mock]:
    existing = list_documents.return_value[0]

    def create_document(**fields) -> dict:
        document = {
            **existing,
            "id": 2,
            "filename": fields["filename"],
            "fileSize": fields["file_size"],
            "status": "uploaded",
        }
        list_documents.return_value = [document, existing]
        return document

    with patch(
        "rag_backend.upload.s3.upload_pdf", return_value="private-key.pdf"
    ) as mock, patch("rag_backend.upload.db.create_document", side_effect=create_document):
        yield mock


@pytest.fixture
def posts(page: Page) -> list[Request]:
    sent: list[Request] = []
    page.on("request", lambda request: sent.append(request) if request.method == "POST" else None)
    return sent


def _open(page: Page, admin_url: str) -> tuple[Locator, Locator, Locator]:
    page.goto(admin_url)
    expect(page.get_by_role("cell", name="guide.pdf")).to_be_visible()
    return (
        page.get_by_label("PDF file"),
        page.get_by_role("button", name="Upload", exact=True),
        page.locator("#upload-result"),
    )


def test_upload_shows_progress_then_refreshes_the_list(
    page: Page, admin_url: str, upload_pdf: Mock, posts: list[Request]
) -> None:
    release = Event()

    def store(*_args) -> str:
        assert release.wait(10)
        return "private-key.pdf"

    upload_pdf.side_effect = store
    file, submit, result = _open(page, admin_url)
    file.set_input_files(PDF)
    submit.press("Enter")
    try:
        expect(result).to_have_text("Uploading manual.pdf")
        expect(file).to_be_disabled()
        expect(submit).to_be_disabled()
        page.locator("#upload-form").evaluate("form => form.requestSubmit()")
    finally:
        release.set()

    expect(result).to_have_text("Uploaded manual.pdf")
    expect(page.get_by_role("cell", name="manual.pdf")).to_be_visible()
    expect(page.locator("#documents-status")).to_have_text("2 documents, newest first")
    expect(file).to_have_value("")
    expect(submit).to_be_enabled()
    expect(submit).to_be_focused()
    assert len(posts) == 1
    upload_pdf.assert_called_once_with(PDF["buffer"], "application/pdf")


def test_invalid_choices_are_refused_without_a_request(
    page: Page, admin_url: str, upload_pdf: Mock, posts: list[Request], tmp_path: Path
) -> None:
    file, submit, result = _open(page, admin_url)

    submit.click()
    expect(result).to_have_text("Choose a PDF to upload.")
    expect(file).to_be_focused()

    file.set_input_files({"name": "note.txt", "mimeType": "text/plain", "buffer": b"hi"})
    expect(result).to_be_empty()
    submit.click()
    expect(result).to_have_text("Only PDF files are allowed.")

    large = tmp_path / "large.pdf"
    large.write_bytes(b"a" * (MAX_FILE_SIZE + 1))
    file.set_input_files(large)
    submit.click()
    expect(result).to_have_text("The PDF is larger than 10 MB.")
    expect(submit).to_be_enabled()
    assert posts == []
    upload_pdf.assert_not_called()


def _bad_gateway(route: Route) -> None:
    route.fulfill(status=502, content_type="text/plain", body="Bad Gateway")


def _connection_refused(route: Route) -> None:
    route.abort("connectionrefused")


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (_bad_gateway, UNFINISHED),
        (_connection_refused, UNFINISHED),
        (None, "Unable to store the uploaded file."),
    ],
    ids=["plain-502", "connection-refused", "storage-failure"],
)
def test_failed_upload_keeps_the_file_and_can_be_retried(
    page: Page,
    admin_url: str,
    upload_pdf: Mock,
    failure: Callable[[Route], None] | None,
    message: str,
) -> None:
    file, submit, result = _open(page, admin_url)
    if failure:
        page.route("**/admin/documents", failure)
    else:
        upload_pdf.side_effect = RuntimeError("private-bucket denied")
    file.set_input_files(PDF)
    submit.press("Enter")

    expect(result).to_contain_text(message)
    expect(result).not_to_contain_text("Bad Gateway")
    expect(result).not_to_contain_text("private-bucket")
    expect(page.get_by_role("cell", name="guide.pdf")).to_be_visible()
    expect(submit).to_be_enabled()
    expect(submit).to_be_focused()

    page.unroute_all()
    upload_pdf.side_effect = None
    submit.press("Enter")
    expect(result).to_have_text("Uploaded manual.pdf")
    expect(page.get_by_role("cell", name="manual.pdf")).to_be_visible()


def test_upload_timeout_says_the_outcome_is_unknown(
    page: Page, admin_url: str, upload_pdf: Mock
) -> None:
    release = Event()
    upload_pdf.side_effect = lambda *_args: release.wait(10) and "private-key.pdf"
    file, submit, result = _open(page, admin_url)
    page.evaluate(
        """() => document.addEventListener("htmx:beforeSend", (event) => {
            window.uploadTimeout = event.detail.xhr.timeout;
            event.detail.xhr.timeout = 200;
        }, { once: true })"""
    )
    file.set_input_files(PDF)
    submit.click()
    try:
        expect(result).to_contain_text(UNFINISHED)
        expect(submit).to_be_enabled()
    finally:
        release.set()
    assert page.evaluate("window.uploadTimeout") == 120000


def test_list_refresh_waits_for_a_refresh_already_running(
    page: Page, admin_url: str, upload_pdf: Mock, list_documents: Mock
) -> None:
    release = Event()
    old = list(list_documents.return_value)
    file, submit, result = _open(page, admin_url)

    def slow_old_list(_limit: int) -> list[dict]:
        list_documents.side_effect = None
        assert release.wait(10)
        return old

    list_documents.side_effect = slow_old_list
    file.set_input_files(PDF)
    page.get_by_role("button", name="Refresh").click()
    submit.click()
    try:
        expect(result).to_have_text("Uploaded manual.pdf")
    finally:
        release.set()
    expect(page.get_by_role("cell", name="manual.pdf")).to_be_visible()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("cell", name="manual.pdf")).to_be_visible()


@pytest.mark.parametrize("path", ["/admin/documents", "/api/upload"])
def test_form_on_another_site_cannot_upload(
    page: Page, admin_url: str, upload_pdf: Mock, path: str
) -> None:
    target = admin_url.removesuffix("/admin") + path
    page.route(
        "http://evil.example/",
        lambda route: route.fulfill(
            content_type="text/html",
            body=f"""<form method="post" enctype="multipart/form-data" action="{target}">
              <input type="file" name="document"></form>""",
        ),
    )
    page.goto("http://evil.example/")
    page.locator("input").set_input_files(PDF)
    with page.expect_response(target) as response:
        page.locator("form").evaluate("form => form.submit()")
    assert response.value.request.headers["origin"] == "http://evil.example"
    assert response.value.status == 403
    upload_pdf.assert_not_called()
