import errno
import json
from unittest.mock import MagicMock, patch

import httpx
import openai
import psycopg
import pytest
from fastapi.testclient import TestClient

from rag_backend.telemetry import start_operation, time_operation

MODEL = {"kind": "model", "name": "generate", "provider": "openai", "model": "test"}
DATABASE = {"kind": "internal", "name": "retrieval.database"}


def _events(capsys) -> list[dict]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def _fail(operation: dict, error: Exception) -> None:
    def run(_):
        raise error

    with pytest.raises(type(error)):
        time_operation(None, operation, run)


def _status_error(status: int, code: str) -> openai.APIStatusError:
    response = httpx.Response(
        status,
        headers={"x-request-id": "req_provider-123"},
        request=httpx.Request("POST", "https://example.test"),
    )
    return openai.APIStatusError(
        "private input", response=response, body={"code": code, "message": "private body"}
    )


def test_search_links_nested_timing_to_the_response(client: TestClient, capsys) -> None:
    provider = MagicMock()
    provider.embeddings.create.return_value = MagicMock(
        data=[MagicMock(embedding=[0.1] * 1536)],
        usage=MagicMock(prompt_tokens=3),
        _request_id="req_embedding",
    )
    with patch("rag_backend.embeddings.openai_client", return_value=provider), patch(
        "rag_backend.retrieval.db.search_chunks", return_value=[]
    ):
        response = client.post("/api/search", json={"question": "private question"})
    events = _events(capsys)
    assert [event["name"] for event in events] == [
        "embedding.generate",
        "retrieval.database",
        "retrieval",
        "POST /api/search",
    ]
    embedding, database, retrieval, request = events
    assert {event["requestId"] for event in events} == {response.headers["x-request-id"]}
    assert embedding["parentId"] == database["parentId"] == retrieval["callId"]
    assert retrieval["parentId"] == request["callId"]
    assert "parentId" not in request
    assert embedding["inputTokens"] == 3
    assert embedding["providerRequestId"] == "req_embedding"
    assert request["httpStatus"] == 200
    assert request["outcome"] == "success"
    assert "private question" not in json.dumps(events)


def test_validation_failure_is_recorded(client: TestClient, capsys) -> None:
    for path in ("/api/search", "/api/chat"):
        response = client.post(path, content=b"{")
        (event,) = _events(capsys)
        assert event["name"] == f"POST {path}"
        assert event["outcome"] == "failure"
        assert event["httpStatus"] == 400
        assert event["requestId"] == response.headers["x-request-id"]


def test_stream_records_first_text_and_usage(client: TestClient, capsys) -> None:
    text = MagicMock(id="chat-1", usage=None)
    text.choices = [MagicMock(delta=MagicMock(content="Hi"), finish_reason="stop")]
    usage = MagicMock(id="chat-1", choices=[])
    usage.usage.prompt_tokens = 12
    usage.usage.completion_tokens = 4
    usage.usage.prompt_tokens_details.cached_tokens = 0
    stream = MagicMock()
    stream.__iter__.side_effect = lambda: iter([text, usage])
    stream.response.headers = {"x-request-id": "req_chat"}
    provider = MagicMock()
    provider.chat.completions.create.return_value = stream
    match = {"id": 1, "documentId": 1, "chunkIndex": 0, "content": "x", "distance": 0.1}
    with patch("rag_backend.chat.retrieve_chunks", return_value=[match]), patch(
        "rag_backend.chat._client", return_value=provider
    ):
        response = client.post(
            "/api/chat",
            json={"question": "Question"},
            headers={"accept": "text/event-stream"},
        )
    generation, request = _events(capsys)
    assert generation["name"] == "answer.generate"
    assert generation["parentId"] == request["callId"]
    assert generation["firstTextMs"] <= generation["durationMs"]
    assert generation["providerRequestId"] == "req_chat"
    assert generation["providerResponseId"] == "chat-1"
    assert (generation["inputTokens"], generation["outputTokens"]) == (12, 4)
    assert generation["cachedInputTokens"] == 0
    assert request["requestId"] == response.headers["x-request-id"]
    assert request["outcome"] == "success"


@pytest.mark.parametrize(
    ("status", "code", "category"),
    [
        (429, "rate_limit_exceeded", "provider_rate_limit"),
        (401, "invalid_api_key", "provider_authentication"),
        (500, "private code", "provider_error"),
    ],
)
def test_provider_errors_keep_only_safe_fields(capsys, status, code, category) -> None:
    _fail(MODEL, _status_error(status, code))
    (event,) = _events(capsys)
    assert event["errorCategory"] == category
    assert event["providerStatus"] == status
    assert event["providerRequestId"] == "req_provider-123"
    assert "private" not in json.dumps(event)


def test_timeout_and_network_errors_are_classified(capsys) -> None:
    request = httpx.Request("POST", "https://example.test")
    _fail(MODEL, openai.APITimeoutError(request=request))
    network = openai.APIConnectionError(request=request)
    network.__cause__ = ConnectionRefusedError(errno.ECONNREFUSED, "private host")
    _fail(MODEL, network)
    timeout, refused = _events(capsys)
    assert timeout["errorCategory"] == "timeout"
    assert refused["errorCategory"] == "network"
    assert refused["errorCode"] == "ECONNREFUSED"


def test_database_errors_are_classified(capsys) -> None:
    _fail(DATABASE, psycopg.OperationalError("private-host refused"))
    _fail(DATABASE, psycopg.errors.UndefinedTable("private table"))
    connection, query = _events(capsys)
    assert connection["errorCategory"] == "database_connection"
    assert query["errorCategory"] == "database_query"
    assert query["errorCode"] == "42P01"
    assert "private" not in json.dumps([connection, query])


def test_finishes_once_and_ignores_invalid_or_late_details(capsys) -> None:
    span = start_operation(None, {"kind": "request", "name": "chat"})
    span.update({"inputTokens": -1, "outputTokens": 1.5, "cachedInputTokens": True})
    span.finish("cancelled", http_status=200)
    span.update({"outputTokens": 20})
    span.mark_first_text()
    span.finish("success")
    (event,) = _events(capsys)
    assert event["outcome"] == "cancelled"
    assert not {"firstTextMs", "inputTokens", "outputTokens", "cachedInputTokens"} & set(event)


def test_logging_failure_does_not_change_the_result() -> None:
    with patch("rag_backend.telemetry.sys.stdout.write", side_effect=OSError("closed")):
        assert time_operation(None, DATABASE, lambda _: 42) == 42
