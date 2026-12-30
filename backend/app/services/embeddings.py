import hashlib
import math
import re
from abc import ABC, abstractmethod

from app.core.config import settings


TOKEN_RE = re.compile(r"[a-z0-9]{2,}")
STOPWORDS = {
    "what", "is", "the", "a", "an", "of", "in", "this", "that", "which", "who", "when",
    "where", "how", "to", "for", "and", "or", "on", "at", "by", "with", "do", "does",
    "are", "was", "were", "be", "have", "has", "from", "about", "please", "tell", "me",
    "show", "can", "you", "give", "find", "all",
}


class EmbeddingProvider(ABC):
    name: str
    mode: str

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class LocalLexicalEmbeddings(EmbeddingProvider):
    """Deterministic hashed word/bigram features. Explicitly NOT semantic AI embeddings."""

    def __init__(self, dim: int | None = None):
        self.dim = dim or settings.embedding_dim
        self.name = f"local_lexical_hash_{self.dim}"
        self.mode = "local_lexical"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]

    def _embed_one(self, text: str) -> list[float]:
        tokens = [t for t in TOKEN_RE.findall(text.lower()) if t not in STOPWORDS]
        features = [(token, 1.0) for token in tokens]
        features.extend((f"{tokens[i]}_{tokens[i + 1]}", 0.35) for i in range(len(tokens) - 1))
        vec = [0.0] * self.dim
        for feat, weight in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign * weight
        norm = math.sqrt(sum(v * v for v in vec))
        return [v / norm for v in vec] if norm else vec


def get_embedding_provider() -> EmbeddingProvider:
    """Local embeddings only; semantic/lexical search never calls an external AI provider."""
    return LocalLexicalEmbeddings()


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0
