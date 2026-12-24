import os

from openai import OpenAI

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_BATCH_SIZE = 64


def create_embeddings(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
    response = client.embeddings.create(
        model=EMBEDDING_MODEL,
        input=texts,
        encoding_format="float",
    )
    return [item.embedding for item in response.data]


def create_embeddings_in_batches(texts: list[str]) -> list[list[float]]:
    embeddings: list[list[float]] = []
    for index in range(0, len(texts), EMBEDDING_BATCH_SIZE):
        batch = texts[index : index + EMBEDDING_BATCH_SIZE]
        vectors = create_embeddings(batch)
        if len(vectors) != len(batch):
            raise RuntimeError("Embedding count mismatch")
        embeddings.extend(vectors)
    return embeddings
