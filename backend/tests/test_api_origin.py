import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

BODY = {"documentId": 1, "question": "refunds"}
ROUTES = pytest.mark.parametrize(
    ("path", "accept"),
    [
        ("/api/extract", "*/*"),
        ("/api/search", "*/*"),
        ("/api/chat", "application/json"),
        ("/api/chat", "text/event-stream"),
    ],
    ids=["extract", "search", "chat-json", "chat-stream"],
)


@ROUTES
@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example", "Host": "127.0.0.1:8000"},
        {"Origin": "null", "Host": "127.0.0.1:8000"},
        {"Origin": "http://127.0.0.1:3000", "Host": "127.0.0.1:8000"},
        {"Origin": "http://evil.example:8000", "Host": "evil.example:8000"},
    ],
    ids=["foreign", "null", "other-port", "non-local-host"],
)
def test_refuses_cross_site_requests_before_any_work(
    client: TestClient, capsys, path: str, accept: str, headers: dict[str, str]
) -> None:
    with patch("starlette.requests.Request.stream") as read_body, patch(
        "rag_backend.db.psycopg.connect"
    ) as connect, patch("rag_backend.s3.boto3.client") as s3_client, patch(
        "rag_backend.embeddings.openai_client"
    ) as embedding_client, patch("rag_backend.chat.openai_client") as chat_client:
        response = client.post(path, json=BODY, headers={**headers, "Accept": accept})
    assert response.status_code == 403
    assert response.json() == {
        "success": False,
        "message": "Cross-site requests are not allowed",
    }
    for call in (read_body, connect, s3_client, embedding_client, chat_client):
        call.assert_not_called()

    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    if path == "/api/extract":
        assert events == []
        return
    (event,) = events
    assert event["name"] == f"POST {path}"
    assert event["outcome"] == "failure"
    assert event["httpStatus"] == 403
    assert event["requestId"] == response.headers["x-request-id"]


@ROUTES
@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "backend:8000"},
        {"Origin": "http://127.0.0.1:8000", "Host": "127.0.0.1:8000"},
    ],
    ids=["no-origin", "same-origin"],
)
def test_accepts_clients_without_an_origin_and_same_origin_pages(
    client: TestClient, path: str, accept: str, headers: dict[str, str]
) -> None:
    with patch(
        "rag_backend.extract.extract_document", return_value={"documentId": 1}
    ), patch("rag_backend.search.retrieve_chunks", return_value=[]), patch(
        "rag_backend.chat.retrieve_chunks", return_value=[]
    ):
        response = client.post(path, json=BODY, headers={**headers, "Accept": accept})
    assert response.status_code == 200
    if accept == "text/event-stream":
        assert response.headers["content-type"].startswith("text/event-stream")
