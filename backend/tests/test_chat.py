import socket
import threading
import time
from unittest.mock import MagicMock, patch

import pytest
import uvicorn
from fastapi.testclient import TestClient

from rag_backend.main import app


MATCH = [
    {
        "id": 1,
        "documentId": 4,
        "chunkIndex": 3,
        "content": "Vacation is 15 days.",
        "distance": 0.04,
    }
]


def test_rejects_invalid_json_for_json_and_stream(client: TestClient) -> None:
    for accept in ("application/json", "text/event-stream"):
        response = client.post(
            "/api/chat",
            content=b"{",
            headers={"content-type": "application/json", "accept": accept},
        )
        assert response.status_code == 400
        assert response.json() == {"success": False, "message": "Invalid request body"}
        assert response.headers["x-request-id"]


def test_rejects_invalid_question(client: TestClient) -> None:
    with patch("rag_backend.chat.retrieve_chunks") as retrieve:
        response = client.post("/api/chat", json={"question": "  "})
    assert response.status_code == 400
    assert response.json() == {"success": False, "message": "Invalid question"}
    retrieve.assert_not_called()


def test_json_fallback_skips_the_model(client: TestClient) -> None:
    with patch("rag_backend.chat.retrieve_chunks", return_value=[]), patch(
        "rag_backend.chat._client"
    ) as client_factory:
        response = client.post("/api/chat", json={"question": "Where is the handbook?"})
    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "answer": "No relevant document content is available.",
        "citations": [],
    }
    client_factory.assert_not_called()


def test_json_answer_uses_retrieved_excerpts(client: TestClient) -> None:
    completion = MagicMock()
    completion.choices = [MagicMock(message=MagicMock(content="15 days [Source 4:3]."))]
    openai_client = MagicMock()
    openai_client.chat.completions.create.return_value = completion
    with patch("rag_backend.chat.retrieve_chunks", return_value=MATCH), patch(
        "rag_backend.chat._client",
        return_value=openai_client,
    ):
        response = client.post("/api/chat", json={"question": "  How much vacation? "})
    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "question": "How much vacation?",
        "answer": "15 days [Source 4:3].",
        "citations": [{"documentId": 4, "chunkIndex": 3, "distance": 0.04}],
    }
    kwargs = openai_client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "gpt-4.1-mini"
    assert kwargs["temperature"] == 0
    assert "Vacation is 15 days." in kwargs["messages"][1]["content"]


def test_chat_json_keeps_non_ascii_text_as_utf8(client: TestClient) -> None:
    completion = MagicMock()
    completion.choices = [MagicMock(message=MagicMock(content="✓ café"))]
    openai_client = MagicMock()
    openai_client.chat.completions.create.return_value = completion
    with patch("rag_backend.chat.retrieve_chunks", return_value=MATCH), patch(
        "rag_backend.chat._client",
        return_value=openai_client,
    ):
        response = client.post("/api/chat", json={"question": "Question"})
    assert "✓ café".encode("utf-8") in response.content
    assert b"\\u2713" not in response.content


def test_stream_fallback_events(client: TestClient) -> None:
    with patch("rag_backend.chat.retrieve_chunks", return_value=[]):
        response = client.post(
            "/api/chat",
            json={"question": "Question"},
            headers={"accept": "text/event-stream"},
        )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache, no-transform"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.headers["vary"] == "Accept"
    assert response.text == (
        'event: sources\ndata: {"type":"sources","citations":[]}\n\n'
        'event: delta\ndata: {"type":"delta","text":"No relevant document content is available."}\n\n'
        'event: done\ndata: {"type":"done"}\n\n'
    )


@pytest.mark.parametrize(
    ("accept", "streams"),
    [
        ("text/event-stream", True),
        ("application/json, TEXT/EVENT-STREAM; q=0.5", True),
        ("application/json", False),
        ("*/*", False),
        ("text/event-stream;q=0", False),
        ("text/event-stream;q=2", False),
        ("text/event-stream;q=invalid", False),
    ],
)
def test_streams_only_for_positive_explicit_acceptance(
    client: TestClient, accept: str, streams: bool
) -> None:
    with patch("rag_backend.chat.retrieve_chunks", return_value=[]):
        response = client.post(
            "/api/chat", json={"question": "Question"}, headers={"accept": accept}
        )
    expected = "text/event-stream" if streams else "application/json"
    assert response.headers["content-type"].startswith(expected)


def test_model_startup_failure_is_a_safe_http_error(client: TestClient) -> None:
    openai_client = MagicMock()
    openai_client.chat.completions.create.side_effect = RuntimeError("private detail")
    with patch("rag_backend.chat.retrieve_chunks", return_value=MATCH), patch(
        "rag_backend.chat._client",
        return_value=openai_client,
    ):
        response = client.post(
            "/api/chat",
            json={"question": "Question"},
            headers={"accept": "text/event-stream"},
        )
    assert response.status_code == 500
    assert response.json() == {"success": False, "message": "Chat failed"}
    assert response.headers["x-request-id"]
    openai_client.close.assert_called_once()


def _model_chunk(text: str | None, finish_reason: str | None) -> MagicMock:
    return MagicMock(
        choices=[MagicMock(delta=MagicMock(content=text), finish_reason=finish_reason)]
    )


@pytest.mark.parametrize("mode", ["throw", "content_filter", "missing-stop", "empty"])
def test_incomplete_model_output_is_not_marked_done(client: TestClient, mode: str) -> None:
    def chunks():
        if mode == "empty":
            yield _model_chunk(None, "stop")
            return
        yield _model_chunk("Partial", None)
        if mode == "throw":
            raise RuntimeError("private detail")
        if mode == "content_filter":
            yield _model_chunk(None, "content_filter")

    openai_client = MagicMock()
    openai_client.chat.completions.create.return_value = chunks()
    with patch("rag_backend.chat.retrieve_chunks", return_value=MATCH), patch(
        "rag_backend.chat._client",
        return_value=openai_client,
    ):
        response = client.post(
            "/api/chat",
            json={"question": "Question"},
            headers={"accept": "text/event-stream"},
        )
    assert ("Partial" in response.text) is (mode != "empty")
    assert "event: error" in response.text
    assert "event: done" not in response.text
    assert "private detail" not in response.text


def test_stream_error_does_not_emit_done(client: TestClient) -> None:
    chunk = MagicMock()
    chunk.choices = [MagicMock(delta=MagicMock(content="Partial"), finish_reason=None)]
    stop = MagicMock()
    stop.choices = [MagicMock(delta=MagicMock(content=None), finish_reason="length")]
    stream = MagicMock()
    stream.__iter__.side_effect = lambda: iter([chunk, stop])
    openai_client = MagicMock()
    openai_client.chat.completions.create.return_value = stream
    with patch("rag_backend.chat.retrieve_chunks", return_value=MATCH), patch(
        "rag_backend.chat._client",
        return_value=openai_client,
    ):
        response = client.post(
            "/api/chat",
            json={"question": "Question"},
            headers={"accept": "text/event-stream"},
        )
    assert "event: error" in response.text
    assert "Answer interrupted. Please try again." in response.text
    assert "event: done" not in response.text
    assert "Partial" in response.text


def test_stream_forwards_chunks_without_added_delay(client: TestClient) -> None:
    def chunks():
        for _ in range(40):
            time.sleep(0.005)
            yield MagicMock(
                choices=[MagicMock(delta=MagicMock(content="t"), finish_reason=None)]
            )
        yield MagicMock(
            choices=[MagicMock(delta=MagicMock(content=None), finish_reason="stop")]
        )

    openai_client = MagicMock()
    openai_client.chat.completions.create.return_value = chunks()
    with patch("rag_backend.chat.retrieve_chunks", return_value=MATCH), patch(
        "rag_backend.chat._client",
        return_value=openai_client,
    ):
        started = time.monotonic()
        response = client.post(
            "/api/chat",
            json={"question": "Question"},
            headers={"accept": "text/event-stream"},
        )
        elapsed = time.monotonic() - started
    assert response.text.count("event: delta") == 40
    assert "event: done" in response.text
    assert elapsed < 1.5


class _SlowStream:
    def __init__(self) -> None:
        self.closed = threading.Event()
        self.started = threading.Event()

    def __iter__(self):
        self.started.set()
        yield MagicMock(
            choices=[MagicMock(delta=MagicMock(content="t1"), finish_reason=None)]
        )
        for index in range(2, 6):
            if self.closed.wait(0.2):
                return
            time.sleep(0.3)
            yield MagicMock(
                choices=[
                    MagicMock(delta=MagicMock(content=f"t{index}"), finish_reason=None)
                ]
            )
        yield MagicMock(
            choices=[MagicMock(delta=MagicMock(content=None), finish_reason="stop")]
        )

    def close(self) -> None:
        self.closed.set()


def _serve() -> tuple[uvicorn.Server, threading.Thread, int]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.05)
    return server, thread, port


def test_disconnect_before_stream_closes_the_model_call() -> None:
    stream = _SlowStream()
    client = MagicMock()
    client.chat.completions.create.side_effect = lambda **kwargs: (
        time.sleep(0.8) or stream
    )
    server, thread, port = _serve()
    try:
        with patch("rag_backend.chat.retrieve_chunks", return_value=MATCH), patch(
            "rag_backend.chat._client",
            return_value=client,
        ):
            sock = socket.create_connection(("127.0.0.1", port), timeout=3)
            body = b'{"question":"Question"}'
            sock.sendall(
                b"POST /api/chat HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Type: application/json\r\nAccept: text/event-stream\r\n"
                b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
            )
            time.sleep(0.2)
            sock.close()
            deadline = time.time() + 2
            while time.time() < deadline and not client.close.called:
                time.sleep(0.05)
            client.close.assert_called()
    finally:
        server.should_exit = True
        thread.join(timeout=2)


def test_disconnect_mid_stream_closes_the_model_stream() -> None:
    stream = _SlowStream()
    client = MagicMock()
    client.chat.completions.create.return_value = stream
    server, thread, port = _serve()
    try:
        with patch("rag_backend.chat.retrieve_chunks", return_value=MATCH), patch(
            "rag_backend.chat._client",
            return_value=client,
        ):
            sock = socket.create_connection(("127.0.0.1", port), timeout=3)
            body = b'{"question":"Question"}'
            sock.sendall(
                b"POST /api/chat HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Type: application/json\r\nAccept: text/event-stream\r\n"
                b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
            )
            sock.settimeout(3)
            data = b""
            while b"event: delta" not in data:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
            sock.close()
            assert stream.closed.wait(2)
    finally:
        server.should_exit = True
        thread.join(timeout=2)


def test_disconnect_during_retrieval_does_not_start_the_model(capsys) -> None:
    retrieval_started = threading.Event()
    release = threading.Event()
    retrieval_finished = threading.Event()

    def retrieve(*args):
        retrieval_started.set()
        release.wait(5)
        retrieval_finished.set()
        return MATCH

    server, thread, port = _serve()
    try:
        with patch("rag_backend.chat.retrieve_chunks", side_effect=retrieve), patch(
            "rag_backend.chat._client"
        ) as client_factory:
            sock = socket.create_connection(("127.0.0.1", port), timeout=3)
            body = b'{"question":"Question"}'
            sock.sendall(
                b"POST /api/chat HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Type: application/json\r\nAccept: text/event-stream\r\n"
                b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
            )
            assert retrieval_started.wait(2)
            sock.close()
            output = ""
            deadline = time.time() + 2
            while time.time() < deadline and "cancelled" not in output:
                time.sleep(0.02)
                output += capsys.readouterr().out
            assert '"outcome":"cancelled"' in output
            assert '"httpStatus":499' in output
            release.set()
            assert retrieval_finished.wait(2)
            time.sleep(0.1)
            client_factory.assert_not_called()
    finally:
        release.set()
        server.should_exit = True
        thread.join(timeout=2)
