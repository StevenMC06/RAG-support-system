from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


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
