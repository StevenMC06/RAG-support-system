from unittest.mock import ANY, patch

from fastapi.testclient import TestClient


def test_rejects_invalid_json(client: TestClient) -> None:
    response = client.post(
        "/api/search",
        content=b"{",
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json() == {"success": False, "message": "Invalid request body"}
    assert response.headers["x-request-id"]


def test_rejects_null_body_as_invalid_question(client: TestClient) -> None:
    response = client.post(
        "/api/search",
        content=b"null",
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json() == {"success": False, "message": "Invalid question"}


def test_rejects_blank_and_overlong_questions(client: TestClient) -> None:
    for question in ("  ", "a" * 2001, "😀" * 1001):
        response = client.post("/api/search", json={"question": question})
        assert response.status_code == 400
        assert response.json() == {"success": False, "message": "Invalid question"}


def test_accepts_one_or_two_leading_boms(client: TestClient) -> None:
    with patch("rag_backend.search.retrieve_chunks", return_value=[]) as retrieve:
        for prefix in (b"\xef\xbb\xbf", b"\xef\xbb\xbf\xef\xbb\xbf"):
            response = client.post(
                "/api/search",
                content=prefix + b'{"question": "  policy  "}',
                headers={"content-type": "application/json"},
            )
            assert response.status_code == 200
            assert response.json() == {
                "success": True,
                "question": "policy",
                "results": [],
            }
    assert retrieve.call_count == 2


def test_accepts_lone_surrogates_and_invalid_utf8(client: TestClient) -> None:
    with patch("rag_backend.search.retrieve_chunks", return_value=[]) as retrieve:
        surrogate = client.post("/api/search", content=b'{"question": "a\\ud800"}')
        invalid = client.post("/api/search", content=b'{"question": "a\xff"}')
    assert surrogate.status_code == 200
    assert b'"question":"a\\ud800"' in surrogate.content
    assert invalid.status_code == 200
    assert invalid.json()["question"] == "a\ufffd"
    assert [call.args[0] for call in retrieve.call_args_list] == ["a\ud800", "a\ufffd"]


def test_returns_trimmed_question_and_results(client: TestClient) -> None:
    results = [
        {
            "id": 1,
            "documentId": 7,
            "chunkIndex": 2,
            "content": "Policy",
            "distance": 0.1,
        }
    ]
    with patch("rag_backend.search.retrieve_chunks", return_value=results) as retrieve:
        response = client.post(
            "/api/search",
            json={"question": "  What is the policy?  "},
        )
    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "question": "What is the policy?",
        "results": results,
    }
    retrieve.assert_called_once_with("What is the policy?", 5, ANY)
    assert response.headers["x-request-id"]


def test_returns_safe_error_when_retrieval_fails(client: TestClient) -> None:
    with patch(
        "rag_backend.search.retrieve_chunks",
        side_effect=RuntimeError("database unavailable"),
    ):
        response = client.post(
            "/api/search",
            json={"question": "secret-question-text"},
        )
    assert response.status_code == 500
    assert response.json() == {"success": False, "message": "Search failed"}
    assert "secret-question-text" not in response.text
    assert "database unavailable" not in response.text
