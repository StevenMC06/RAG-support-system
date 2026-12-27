import socket
from collections.abc import Iterator
from datetime import datetime
from threading import Thread
from time import monotonic, sleep
from unittest.mock import Mock, patch

import pytest
import uvicorn

from rag_backend.main import app

DOCUMENT = {
    "id": 1,
    "filename": "guide.pdf",
    "storagePath": "storage-key.pdf",
    "fileType": "application/pdf",
    "fileSize": 2048,
    "status": "processed",
    "uploadedAt": datetime(2026, 12, 6, 9, 5),
}


@pytest.fixture(scope="module")
def admin_url() -> Iterator[str]:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        deadline = monotonic() + 10
        while not server.started:
            assert thread.is_alive() and monotonic() < deadline
            sleep(0.02)
        yield f"http://127.0.0.1:{listener.getsockname()[1]}/admin"
        server.should_exit = True
        thread.join(timeout=10)


@pytest.fixture
def list_documents() -> Iterator[Mock]:
    with patch("rag_backend.upload.db.list_documents", return_value=[DOCUMENT]) as mock:
        yield mock
