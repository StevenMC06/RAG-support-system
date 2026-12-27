from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from rag_backend.embeddings import create_embeddings, create_embeddings_in_batches


def _client() -> MagicMock:
    client = MagicMock()
    client.embeddings.create.return_value = MagicMock(
        data=[MagicMock(embedding=[0.1, 0.2])]
    )
    return client


def test_empty_input_does_not_call_the_provider() -> None:
    with patch("rag_backend.embeddings.openai_client") as factory:
        assert create_embeddings([]) == []
    factory.assert_not_called()


def test_create_embeddings_uses_small_model_and_float_encoding() -> None:
    client = _client()
    with patch("rag_backend.embeddings.openai_client", return_value=client):
        assert create_embeddings(["policy"]) == [[0.1, 0.2]]
    client.embeddings.create.assert_called_once_with(
        model="text-embedding-3-small",
        input=["policy"],
        encoding_format="float",
    )
    client.close.assert_called_once()


def test_batches_embeddings_in_groups_of_64() -> None:
    texts = [f"chunk {index}" for index in range(130)]

    def fake_create(batch: list[str], timeout: float) -> list[list[float]]:
        return [[float(text.split()[1])] for text in batch]

    with patch("rag_backend.embeddings.create_embeddings", side_effect=fake_create) as create:
        vectors = create_embeddings_in_batches(texts)

    assert [len(call.args[0]) for call in create.call_args_list] == [64, 64, 2]
    assert [vector[0] for vector in vectors] == [float(index) for index in range(130)]


def test_all_attempts_share_the_remaining_time() -> None:
    with patch(
        "rag_backend.embeddings.create_embeddings", return_value=[[0.1]]
    ) as create:
        create_embeddings_in_batches(["policy"], timeout=30)
    assert create.call_args.kwargs["timeout"] == pytest.approx(10, abs=0.1)


def test_stops_when_no_time_remains() -> None:
    clock = SimpleNamespace(monotonic=MagicMock(side_effect=[0, 31]))
    with patch("rag_backend.embeddings.time", clock), patch(
        "rag_backend.embeddings.create_embeddings"
    ) as create, pytest.raises(TimeoutError):
        create_embeddings_in_batches(["policy"], timeout=30)
    create.assert_not_called()
