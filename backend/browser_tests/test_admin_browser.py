import socket
from collections.abc import Callable, Iterator
from datetime import datetime
from threading import Thread
from time import monotonic, sleep
from unittest.mock import Mock, patch

import pytest
import uvicorn
from playwright.sync_api import Page, Route, expect

from rag_backend.main import app

DOCUMENT = {
    "id": 1,
    "filename": "guide.pdf",
    "storagePath": "storage-key.pdf",
    "fileType": "application/pdf",
    "fileSize": 2048,
    "status": "processed",
    "uploadedAt": datetime(2026, 12, 6, 9, 5),
}


@pytest.fixture(scope="module")
def admin_url() -> Iterator[str]:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        deadline = monotonic() + 10
        while not server.started:
            assert thread.is_alive() and monotonic() < deadline
            sleep(0.02)
        yield f"http://127.0.0.1:{listener.getsockname()[1]}/admin"
        server.should_exit = True
        thread.join(timeout=10)


@pytest.fixture
def list_documents() -> Iterator[Mock]:
    with patch("rag_backend.upload.db.list_documents", return_value=[DOCUMENT]) as mock:
        yield mock


def _bad_gateway(route: Route) -> None:
    route.fulfill(status=502, content_type="text/plain", body="Bad Gateway")


def _connection_refused(route: Route) -> None:
    route.abort("connectionrefused")


@pytest.mark.parametrize(
    "failure",
    [_bad_gateway, _connection_refused, None],
    ids=["plain-502", "connection-refused", "application-500"],
)
def test_failed_refresh_shows_error_and_retry_recovers(
    page: Page,
    admin_url: str,
    list_documents: Mock,
    failure: Callable[[Route], None] | None,
) -> None:
    documents = page.locator("#documents")
    status = page.get_by_role("status")
    refresh = page.get_by_role("button", name="Refresh")
    retry = page.get_by_role("button", name="Retry")

    page.goto(admin_url)
    expect(documents.get_by_role("cell", name="guide.pdf")).to_be_visible()

    if failure:
        page.route("**/admin/documents", failure)
    else:
        list_documents.side_effect = RuntimeError("private-host refused")
    refresh.press("Enter")

    expect(status).to_have_text("Documents unavailable")
    expect(documents).to_contain_text("Could not load documents.")
    expect(documents).not_to_contain_text("Bad Gateway")
    expect(documents).not_to_contain_text("private-host")
    expect(documents.get_by_role("table")).to_have_count(0)
    expect(refresh).to_be_enabled()
    expect(refresh).to_be_focused()

    page.unroute_all()
    list_documents.side_effect = None
    retry.press("Enter")

    expect(documents.get_by_role("cell", name="guide.pdf")).to_be_visible()
    expect(status).to_have_text("1 document, newest first")
    expect(retry).to_have_count(0)
    expect(refresh).to_be_enabled()
    expect(refresh).to_be_focused()
