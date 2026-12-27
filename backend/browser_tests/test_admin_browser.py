from collections.abc import Callable
from unittest.mock import Mock

import pytest
from playwright.sync_api import Page, Route, expect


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
