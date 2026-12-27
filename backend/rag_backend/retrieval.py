import math
from typing import Any

from rag_backend import db, embeddings
from rag_backend.telemetry import TraceContext, time_operation

EMBEDDING_DIMENSIONS = 1536


def _safe_limit(limit: int) -> int:
    return max(1, min(10, math.floor(limit)))


def retrieve_chunks(
    question: str,
    limit: int = 5,
    trace: TraceContext | None = None,
) -> list[dict[str, Any]]:
    return time_operation(
        trace,
        {"kind": "internal", "name": "retrieval"},
        lambda retrieval_trace: _retrieve(question, limit, retrieval_trace),
    )


def _retrieve(question: str, limit: int, trace: TraceContext) -> list[dict[str, Any]]:
    vectors = embeddings.create_embeddings([question], trace)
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
    return time_operation(
        trace,
        {"kind": "internal", "name": "retrieval.database"},
        lambda _: db.search_chunks(query, _safe_limit(limit)),
    )
