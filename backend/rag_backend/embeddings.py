import time

from openai import DEFAULT_MAX_RETRIES

from rag_backend.openai_client import openai_client
from rag_backend.telemetry import TraceContext, time_operation

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_BATCH_SIZE = 64


def _request_embeddings(texts: list[str], timeout: float | None):
    client = openai_client(timeout)
    try:
        return client.embeddings.create(
            model=EMBEDDING_MODEL,
            input=texts,
            encoding_format="float",
        )
    finally:
        client.close()


def create_embeddings(
    texts: list[str],
    trace: TraceContext | None = None,
    timeout: float | None = None,
) -> list[list[float]]:
    if not texts:
        return []
    response = time_operation(
        trace,
        {
            "kind": "model",
            "name": "embedding.generate",
            "provider": "openai",
            "model": EMBEDDING_MODEL,
        },
        lambda _: _request_embeddings(texts, timeout),
        lambda result: {
            "providerRequestId": getattr(result, "_request_id", None),
            "inputTokens": getattr(result.usage, "prompt_tokens", None),
        },
    )
    return [item.embedding for item in response.data]


def create_embeddings_in_batches(
    texts: list[str],
    timeout: float = 300,
) -> list[list[float]]:
    embeddings: list[list[float]] = []
    deadline = time.monotonic() + timeout
    for index in range(0, len(texts), EMBEDDING_BATCH_SIZE):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("extract transaction timed out")
        batch = texts[index : index + EMBEDDING_BATCH_SIZE]
        vectors = create_embeddings(batch, timeout=remaining / (DEFAULT_MAX_RETRIES + 1))
        if len(vectors) != len(batch):
            raise RuntimeError("Embedding count mismatch")
        embeddings.extend(vectors)
    return embeddings
