"""Local embeddings: no API key, and customer text never leaves the server for retrieval."""
import asyncio
import hashlib
import math
import re
import threading
from functools import lru_cache

from app.config import get_config
from app.models import EMBEDDING_DIMENSIONS

# One at a time: jobs that start together must not each load the model.
_LOCK = threading.Lock()


@lru_cache
def _model():
    from fastembed import TextEmbedding
    config = get_config()
    return TextEmbedding(config.embedding_model, cache_dir=config.embedding_cache_dir, threads=2)


def _hash_embedding(content: str) -> list[float]:
    """Character n-gram hashing. Lexical only: for tests and very small servers."""
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for word in re.findall(r"\w+", content.lower()):
        padded = f"^{word}$"
        for gram in [padded[i:i + 4] for i in range(max(1, len(padded) - 3))]:
            digest = int.from_bytes(hashlib.md5(gram.encode(), usedforsecurity=False).digest()[:4])
            vector[digest % EMBEDDING_DIMENSIONS] += 1.0
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector] if any(vector) else [1.0 / math.sqrt(EMBEDDING_DIMENSIONS)] * EMBEDDING_DIMENSIONS


def _local_embeddings(texts: list[str]) -> list[list[float]]:
    with _LOCK:
        return [v.tolist() for v in _model().embed(texts, batch_size=16)]


async def embed(texts: list[str]) -> list[list[float]]:
    if get_config().embedding_provider == "hash":
        return [_hash_embedding(t) for t in texts]
    return await asyncio.to_thread(_local_embeddings, texts)


def similarity_floor() -> float:
    return 0.25 if get_config().embedding_provider == "hash" else 0.35


if __name__ == "__main__":  # used by the Docker build to bake the model into the image
    _model()
