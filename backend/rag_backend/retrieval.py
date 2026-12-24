import math
from typing import Any

from rag_backend import db, embeddings

EMBEDDING_DIMENSIONS = 1536


def _safe_limit(limit: int) -> int:
    return max(1, min(10, math.floor(limit)))


def retrieve_chunks(question: str, limit: int = 5) -> list[dict[str, Any]]:
    vectors = embeddings.create_embeddings([question], max_retries=None)
    query = vectors[0] if vectors else None
    if (
        not query
        or len(query) != EMBEDDING_DIMENSIONS
        or not all(
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            for value in query
        )
    ):
        raise RuntimeError("Invalid query embedding")
    return db.search_chunks(query, _safe_limit(limit))
