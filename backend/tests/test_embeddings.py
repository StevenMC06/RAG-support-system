import os
from unittest.mock import MagicMock, patch

from rag_backend.embeddings import create_embeddings, create_embeddings_in_batches


def test_empty_input_does_not_call_the_provider() -> None:
    with patch("rag_backend.embeddings.OpenAI") as openai_cls:
        assert create_embeddings([]) == []
    openai_cls.assert_not_called()


def test_create_embeddings_uses_small_model_and_float_encoding() -> None:
    client = MagicMock()
    client.embeddings.create.return_value = MagicMock(
        data=[MagicMock(embedding=[0.1, 0.2])]
    )
    with patch("rag_backend.embeddings.OpenAI", return_value=client):
        assert create_embeddings(["policy"]) == [[0.1, 0.2]]
    client.embeddings.create.assert_called_once_with(
        model="text-embedding-3-small",
        input=["policy"],
        encoding_format="float",
    )


def test_embedding_client_disables_retries() -> None:
    client = MagicMock()
    client.embeddings.create.return_value = MagicMock(
        data=[MagicMock(embedding=[0.1])]
    )
    with patch("rag_backend.embeddings.OpenAI", return_value=client) as openai_cls:
        create_embeddings(["policy"], timeout=12)
    openai_cls.assert_called_once_with(
        api_key=os.environ.get("OPENAI_API_KEY"),
        timeout=12,
        max_retries=0,
    )


def test_search_embeddings_keep_the_provider_retry_default() -> None:
    client = MagicMock()
    client.embeddings.create.return_value = MagicMock(
        data=[MagicMock(embedding=[0.1])]
    )
    with patch("rag_backend.embeddings.OpenAI", return_value=client) as openai_cls:
        create_embeddings(["policy"], max_retries=None)
    openai_cls.assert_called_once_with(
        api_key=os.environ.get("OPENAI_API_KEY"),
        timeout=None,
    )


def test_batches_embeddings_in_groups_of_64() -> None:
    texts = [f"chunk {index}" for index in range(130)]

    def fake_create(batch: list[str], timeout: float | None = None) -> list[list[float]]:
        return [[float(text.split()[1])] for text in batch]

    with patch("rag_backend.embeddings.create_embeddings", side_effect=fake_create) as create:
        vectors = create_embeddings_in_batches(texts)

    assert [len(call.args[0]) for call in create.call_args_list] == [64, 64, 2]
    assert [vector[0] for vector in vectors] == [float(index) for index in range(130)]
