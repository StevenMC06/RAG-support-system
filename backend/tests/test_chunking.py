import pytest

from rag_backend.chunking import chunk_text


def test_returns_no_chunks_for_blank_input() -> None:
    assert chunk_text(" \n\t ") == []


def test_normalizes_whitespace_and_assigns_consecutive_indexes() -> None:
    chunks = chunk_text(
        " First sentence.\r\n\r\n\r\nSecond sentence. ",
        target_tokens=20,
        max_tokens=30,
        overlap_tokens=0,
    )
    assert len(chunks) == 1
    assert chunks[0]["content"] == "First sentence.\n\nSecond sentence."
    assert chunks[0]["chunkIndex"] == 0
    assert chunks[0]["tokenCount"] > 0


def test_keeps_oversized_input_within_maximum() -> None:
    chunks = chunk_text(
        "word " * 120,
        target_tokens=20,
        max_tokens=25,
        overlap_tokens=0,
    )
    assert len(chunks) > 1
    assert [chunk["chunkIndex"] for chunk in chunks] == list(range(len(chunks)))
    assert all(chunk["tokenCount"] <= 25 for chunk in chunks)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"target_tokens": 0}, "targetTokens must be greater than 0"),
        (
            {"target_tokens": 10, "max_tokens": 9},
            "maxTokens must be greater than or equal to targetTokens",
        ),
        (
            {"target_tokens": 10, "overlap_tokens": 10},
            "overlapTokens must be non-negative and smaller than targetTokens",
        ),
    ],
)
def test_rejects_invalid_options(kwargs: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        chunk_text("text", **kwargs)


def test_default_limits_match_extract_route() -> None:
    chunks = chunk_text("Refunds are available within 30 days.")
    assert chunks
    assert all(chunk["tokenCount"] <= 600 for chunk in chunks)
