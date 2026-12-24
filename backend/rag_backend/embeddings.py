import os
import time

from openai import OpenAI

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_BATCH_SIZE = 64


def create_embeddings(
    texts: list[str],
    timeout: float | None = None,
    max_retries: int | None = 0,
) -> list[list[float]]:
    if not texts:
        return []
    client_kwargs: dict[str, object] = {
        "api_key": os.environ.get("OPENAI_API_KEY"),
        "timeout": timeout,
    }
    if max_retries is not None:
        client_kwargs["max_retries"] = max_retries
    client = OpenAI(**client_kwargs)
    response = client.embeddings.create(
        model=EMBEDDING_MODEL,
        input=texts,
        encoding_format="float",
    )
    return [item.embedding for item in response.data]


def create_embeddings_in_batches(
    texts: list[str],
    timeout: float | None = 300,
) -> list[list[float]]:
    embeddings: list[list[float]] = []
    deadline = None if timeout is None else time.monotonic() + timeout
    for index in range(0, len(texts), EMBEDDING_BATCH_SIZE):
        remaining = None
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("extract transaction timed out")
        batch = texts[index : index + EMBEDDING_BATCH_SIZE]
        vectors = create_embeddings(batch, timeout=remaining)
        if len(vectors) != len(batch):
            raise RuntimeError("Embedding count mismatch")
        embeddings.extend(vectors)
    return embeddings
