import os
import subprocess
import sys
from pathlib import Path


def test_app_imports_without_network_access() -> None:
    env = {key: value for key, value in os.environ.items() if key != "TIKTOKEN_CACHE_DIR"}
    script = (
        "import socket\n"
        "def blocked(*args, **kwargs): raise OSError('network blocked')\n"
        "socket.getaddrinfo = blocked\n"
        "socket.socket.connect = blocked\n"
        "import rag_backend.main\n"
        "from rag_backend.chunking import count_tokens\n"
        "print(count_tokens('hello world'))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "2"
