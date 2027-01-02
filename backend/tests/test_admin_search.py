from collections.abc import Iterator
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from rag_backend.main import app

ORIGIN = "http://127.0.0.1:8000"
PATH = "/admin/search"
CHUNKS = [
    {"id": 4, "documentId": 7, "chunkIndex": 2, "content": "Refunds take 30 days.", "distance": 0.12345},
    {"id": 9, "documentId": 8, "chunkIndex": 0, "content": "Contact support.", "distance": 1},
]


@pytest.fixture
def client() -> TestClient:
    return TestClient(app, base_url=ORIGIN)


@pytest.fixture
def retrieve() -> Iterator[Mock]:
    with patch("rag_backend.search.retrieve_chunks", return_value=CHUNKS) as mock:
        yield mock


@pytest.fixture
def filenames() -> Iterator[Mock]:
    with patch(
        "rag_backend.db.document_filenames", return_value={7: "refunds.pdf", 8: "contact.pdf"}
    ) as mock:
        yield mock


def _search(client: TestClient, question: str):
    return client.post(PATH, data={"question": question}, headers={"Origin": ORIGIN})


def test_page_offers_search_with_the_server_question_limit(client: TestClient) -> None:
    html = client.get("/admin").text
    assert 'hx-post="/admin/search"' in html
    assert 'data-max-length="2000"' in html
    assert """hx-request='{"timeout":60000}'""" in html


def test_lists_passages_in_order_with_references_and_distances(
    client: TestClient, retrieve: Mock, filenames: Mock
) -> None:
    response = _search(client, "  How long do refunds take?  ")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    assert "x-admin-fragment" in response.headers
    expected = [
        "2 passages, closest first",
        "How long do refunds take?",
        "refunds.pdf",
        "Document 7",
        "Chunk 2",
        "Distance 0.1235",
        "Refunds take 30 days.",
        "contact.pdf",
        "Document 8",
        "Chunk 0",
        "Distance 1.0000",
        "Contact support.",
    ]
    positions = [response.text.index(text) for text in expected]
    assert positions == sorted(positions)
    retrieve.assert_called_once_with("How long do refunds take?", 5, None)
    filenames.assert_called_once_with([7, 8])


def test_missing_filename_and_distance_are_named(
    client: TestClient, retrieve: Mock, filenames: Mock
) -> None:
    retrieve.return_value = [{**CHUNKS[0], "distance": None}]
    filenames.return_value = {}
    html = _search(client, "refunds").text
    assert "1 passage, closest first" in html
    assert "Unknown document" in html
    assert "Distance unknown" in html


def test_empty_results_have_their_own_message(
    client: TestClient, retrieve: Mock, filenames: Mock
) -> None:
    retrieve.return_value = []
    response = _search(client, "refunds")
    assert response.status_code == 200
    assert "No passages found." in response.text
    assert "<ol" not in response.text
    filenames.assert_not_called()


@pytest.mark.parametrize(
    "data",
    [{}, {"question": " \n "}, {"question": "a" * 2001}, {"question": "😀" * 1001}],
    ids=["missing", "blank", "too-long", "too-long-utf16"],
)
def test_refuses_invalid_questions(
    client: TestClient, retrieve: Mock, data: dict[str, str]
) -> None:
    response = client.post(PATH, data=data, headers={"Origin": ORIGIN})
    assert response.status_code == 400
    assert '<span class="message-error">Invalid question.</span>' in response.text
    assert "x-admin-fragment" in response.headers
    retrieve.assert_not_called()


def test_refuses_a_file_as_the_question(client: TestClient, retrieve: Mock) -> None:
    response = client.post(
        PATH, files={"question": ("a.txt", b"refunds")}, headers={"Origin": ORIGIN}
    )
    assert response.status_code == 400
    assert "Invalid question." in response.text
    retrieve.assert_not_called()


@pytest.mark.parametrize("failing", ["retrieval", "filenames"])
def test_failure_hides_details(
    client: TestClient, retrieve: Mock, filenames: Mock, failing: str
) -> None:
    mock = retrieve if failing == "retrieval" else filenames
    mock.side_effect = RuntimeError("private-host refused")
    response = _search(client, "secret question")
    assert response.status_code == 500
    assert '<span class="message-error">Search failed.</span>' in response.text
    assert "x-admin-fragment" in response.headers
    assert "private-host" not in response.text
    assert "secret question" not in response.text


def test_escapes_questions_filenames_and_passages(
    client: TestClient, retrieve: Mock, filenames: Mock
) -> None:
    markup = '"><img src=x onerror=alert(1)>'
    retrieve.return_value = [{**CHUNKS[0], "content": markup}]
    filenames.return_value = {7: f"{markup}.pdf"}
    html = _search(client, markup).text
    assert "<img" not in html
    assert html.count("&lt;img src=x onerror=alert(1)&gt;") == 3


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"HX-Request": "true"},
        {"Origin": "null"},
        {"Origin": "https://evil.example"},
        {"Origin": "http://127.0.0.1:3000"},
        {"Origin": "http://evil.example:8000", "Host": "evil.example:8000"},
    ],
)
def test_refuses_cross_site_requests_before_reading_the_body(
    client: TestClient, retrieve: Mock, headers: dict[str, str]
) -> None:
    with patch("starlette.requests.Request.stream") as read_body:
        response = client.post(PATH, data={"question": "refunds"}, headers=headers)
    assert response.status_code == 403
    assert "x-admin-fragment" in response.headers
    read_body.assert_not_called()
    retrieve.assert_not_called()
