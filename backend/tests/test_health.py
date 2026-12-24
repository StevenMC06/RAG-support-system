from unittest.mock import patch

from fastapi.testclient import TestClient


def test_reports_ok_when_pgvector_is_installed(client: TestClient) -> None:
    with patch("rag_backend.main.db.pgvector_installed", return_value=True):
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_reports_unavailable_when_pgvector_is_missing(client: TestClient) -> None:
    with patch("rag_backend.main.db.pgvector_installed", return_value=False):
        response = client.get("/api/health")

    assert response.status_code == 503
    assert response.json() == {"ok": False}


def test_reports_unavailable_when_database_check_fails(client: TestClient) -> None:
    with patch(
        "rag_backend.main.db.pgvector_installed",
        side_effect=RuntimeError("connection refused"),
    ):
        response = client.get("/api/health")

    body = response.json()
    assert response.status_code == 503
    assert body == {"ok": False}
    assert "connection refused" not in response.text
