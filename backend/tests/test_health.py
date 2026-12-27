import socket
import threading
import time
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


def test_returns_503_quickly_when_database_does_not_answer(
    client: TestClient, monkeypatch
) -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    held: list[socket.socket] = []

    def accept_and_hang() -> None:
        try:
            conn, _addr = server.accept()
            held.append(conn)
            time.sleep(30)
        except OSError:
            return

    thread = threading.Thread(target=accept_and_hang, daemon=True)
    thread.start()
    monkeypatch.setenv(
        "DATABASE_URL",
        f"postgresql://rag_user:rag_password@127.0.0.1:{port}/rag_support",
    )

    started = time.monotonic()
    try:
        response = client.get("/api/health")
    finally:
        server.close()
        for conn in held:
            conn.close()

    elapsed = time.monotonic() - started
    assert response.status_code == 503
    assert response.json() == {"ok": False}
    assert elapsed < 8
    assert "timeout" not in response.text.lower()


def test_api_docs_pages_are_not_served(client: TestClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404
