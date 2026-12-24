from unittest.mock import patch

import pytest

from rag_backend.retrieval import retrieve_chunks


def test_rejects_a_short_query_embedding() -> None:
    with patch(
        "rag_backend.retrieval.embeddings.create_embeddings",
        return_value=[[1.0] * 1535],
    ), patch("rag_backend.retrieval.db.search_chunks") as search_chunks:
        with pytest.raises(RuntimeError, match="Invalid query embedding"):
            retrieve_chunks("How do I reset my password?")
    search_chunks.assert_not_called()


def test_clamps_the_search_limit() -> None:
    embedding = [0.25] * 1536
    expected = [
        {
            "id": 2,
            "documentId": 1,
            "chunkIndex": 0,
            "content": "Reset instructions",
            "distance": 0.01,
        }
    ]
    with patch(
        "rag_backend.retrieval.embeddings.create_embeddings",
        return_value=[embedding],
    ) as create_embeddings, patch(
        "rag_backend.retrieval.db.search_chunks",
        return_value=expected,
    ) as search_chunks:
        assert retrieve_chunks("Reset password", 99) == expected
    create_embeddings.assert_called_once_with(["Reset password"], max_retries=None)
    search_chunks.assert_called_once_with(embedding, 10)
