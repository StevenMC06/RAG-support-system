import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from openai import DEFAULT_MAX_RETRIES, DEFAULT_TIMEOUT

from rag_backend.embeddings import create_embeddings
from rag_backend.openai_client import openai_client

MATCH = [
    {"id": 1, "documentId": 4, "chunkIndex": 3, "content": "Policy", "distance": 0.04}
]


class _Provider(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_POST(self) -> None:
        raw = self.rfile.read(int(self.headers["content-length"]))
        body = json.loads(raw)
        self.server.seen.append((self.headers.get("authorization"), body))
        if self.server.failures:
            self.send_response(self.server.failures.pop(0))
            self.send_header("retry-after-ms", "1")
            self.send_header("content-length", "0")
            self.end_headers()
            return
        if self.path.endswith("/embeddings"):
            payload = {
                "object": "list",
                "model": body["model"],
                "data": [{"object": "embedding", "index": 0, "embedding": [0.5]}],
                "usage": {"prompt_tokens": 1, "total_tokens": 1},
            }
            content, kind = json.dumps(payload).encode(), "application/json"
        elif body.get("stream"):
            chunk = {
                "id": "chat-1",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": body["model"],
                "choices": [
                    {"index": 0, "delta": {"content": "Yes"}, "finish_reason": "stop"}
                ],
            }
            content = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode()
            kind = "text/event-stream"
        else:
            payload = {
                "id": "chat-1",
                "object": "chat.completion",
                "created": 1,
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Yes"},
                        "finish_reason": "stop",
                    }
                ],
            }
            content, kind = json.dumps(payload).encode(), "application/json"
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


@pytest.fixture
def provider(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Provider)
    server.seen = []
    server.failures = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


def test_keeps_sdk_timeout_and_retry_defaults(provider) -> None:
    client = openai_client()
    assert client.timeout == DEFAULT_TIMEOUT
    assert client.max_retries == DEFAULT_MAX_RETRIES
    client.close()
    limited = openai_client(12)
    assert limited.timeout == 12
    limited.close()


def test_embeddings_retry_a_temporary_failure(provider) -> None:
    provider.failures = [429, 500]
    assert create_embeddings(["policy"], timeout=5) == [[0.5]]
    assert len(provider.seen) == 3


def test_embeddings_send_lone_surrogates_with_authorization(provider) -> None:
    assert create_embeddings(["a\ud800"]) == [[0.5]]
    authorization, body = provider.seen[0]
    assert authorization == "Bearer test-key"
    assert body["input"] == ["a\ud800"]


@pytest.mark.parametrize("accept", ["application/json", "text/event-stream"])
def test_chat_sends_lone_surrogates_with_authorization(
    client: TestClient, provider, accept: str
) -> None:
    with patch("rag_backend.chat.retrieve_chunks", return_value=MATCH):
        response = client.post(
            "/api/chat",
            content=b'{"question": "a\\ud800"}',
            headers={"accept": accept},
        )
    assert response.status_code == 200
    assert "Yes" in response.text
    authorization, body = provider.seen[0]
    assert authorization == "Bearer test-key"
    assert "a\ud800" in body["messages"][1]["content"]
