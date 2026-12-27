import os
import re
from pathlib import Path

import tiktoken

os.environ.setdefault(
    "TIKTOKEN_CACHE_DIR", str(Path(__file__).resolve().parent / "tiktoken_cache")
)
TOKENIZER = tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(TOKENIZER.encode(text))


def clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_into_sentences(text: str) -> list[str]:
    matches = re.findall(r'[^.!?]+[.!?]+(?:["\')\]]+)?|[^.!?]+$', text)
    return [sentence.strip() for sentence in matches if sentence.strip()]


def split_oversized_text(text: str, max_tokens: int) -> list[dict]:
    token_ids = TOKENIZER.encode(text)
    units = []
    for start in range(0, len(token_ids), max_tokens):
        token_slice = token_ids[start : start + max_tokens]
        decoded = TOKENIZER.decode(token_slice).strip()
        if not decoded:
            continue
        units.append({"text": decoded, "tokenCount": len(token_slice)})
    return units


def create_units(text: str, max_tokens: int) -> list[dict]:
    paragraphs = [paragraph.strip() for paragraph in re.split(r"\n\s*\n", text) if paragraph.strip()]
    units: list[dict] = []
    for paragraph in paragraphs:
        if count_tokens(paragraph) <= max_tokens:
            units.append({"text": paragraph, "tokenCount": count_tokens(paragraph)})
            continue
        for sentence in split_into_sentences(paragraph):
            if count_tokens(sentence) <= max_tokens:
                units.append({"text": sentence, "tokenCount": count_tokens(sentence)})
            else:
                units.extend(split_oversized_text(sentence, max_tokens))
    return units


def get_overlap_units(previous_units: list[dict], overlap_tokens: int) -> list[dict]:
    if overlap_tokens == 0:
        return []
    overlap_units: list[dict] = []
    total_tokens = 0
    for unit in reversed(previous_units):
        if overlap_units and total_tokens + unit["tokenCount"] > overlap_tokens:
            break
        overlap_units.insert(0, unit)
        total_tokens += unit["tokenCount"]
        if total_tokens >= overlap_tokens:
            break
    return overlap_units


def chunk_text(
    raw_text: str,
    target_tokens: int = 500,
    max_tokens: int = 600,
    overlap_tokens: int = 75,
) -> list[dict]:
    if target_tokens <= 0:
        raise ValueError("targetTokens must be greater than 0")
    if max_tokens < target_tokens:
        raise ValueError("maxTokens must be greater than or equal to targetTokens")
    if overlap_tokens < 0 or overlap_tokens >= target_tokens:
        raise ValueError("overlapTokens must be non-negative and smaller than targetTokens")

    cleaned = clean_text(raw_text)
    if not cleaned:
        return []

    units = create_units(cleaned, max_tokens)
    chunks: list[dict] = []
    current_units: list[dict] = []
    current_token_count = 0

    for unit in units:
        separator_tokens = 1 if current_units else 0
        proposed = current_token_count + separator_tokens + unit["tokenCount"]
        if current_units and proposed > target_tokens:
            content = "\n\n".join(item["text"] for item in current_units)
            chunks.append(
                {
                    "content": content,
                    "chunkIndex": len(chunks),
                    "tokenCount": count_tokens(content),
                }
            )
            current_units = get_overlap_units(current_units, overlap_tokens)
            while current_units and count_tokens(
                "\n\n".join(item["text"] for item in [*current_units, unit])
            ) > max_tokens:
                current_units.pop(0)
            current_token_count = count_tokens(
                "\n\n".join(item["text"] for item in current_units)
            )

        current_units.append(unit)
        current_token_count = count_tokens(
            "\n\n".join(item["text"] for item in current_units)
        )
        if current_token_count > max_tokens:
            raise ValueError(f"Chunk exceeded maxTokens: {current_token_count}")

    if current_units:
        content = "\n\n".join(item["text"] for item in current_units)
        chunks.append(
            {
                "content": content,
                "chunkIndex": len(chunks),
                "tokenCount": count_tokens(content),
            }
        )
    return chunks
