"""Embedding and reranking models behind small interfaces.

  * `FastEmbedEmbedder` / `FastEmbedReranker`: ONNX models (bge-small-en-v1.5, MiniLM cross-encoder) that run on CPU,
    so the serving container needs no GPU. Model files are baked into the Docker image at build time.
  * `HashEmbedder` / `OverlapReranker`: deterministic, dependency-free stand-ins for tests and CI. They are lexical,
    so CI retrieval numbers are a regression signal, not a quality claim.

The embedder's `model_id` is written to `app_meta` at ingestion and checked at serving time: querying vectors made
by a different model silently returns garbage, so we fail fast instead.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from functools import lru_cache
from itertools import pairwise
from typing import Protocol

import numpy as np

from backend.app.settings import Settings

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    [
        "the",
        "a",
        "an",
        "of",
        "and",
        "or",
        "to",
        "in",
        "for",
        "on",
        "by",
        "with",
        "at",
        "from",
        "as",
        "is",
        "was",
        "were",
        "be",
        "been",
        "are",
        "what",
        "which",
        "how",
        "did",
        "does",
        "do",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "their",
        "our",
        "year",
        "ended",
    ]
)


def _stem(token: str) -> str:
    for suffix in ("ations", "ation", "ings", "ing", "ies", "ed", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= (4 if suffix == "ed" else 3):
            return token[: -len(suffix)]
    return token


def lexical_tokens(text: str) -> list[str]:
    return [_stem(t) for t in _TOKEN_RE.findall(text.lower()) if t not in _STOP]


class Embedder(Protocol):
    model_id: str
    dim: int

    def embed_documents(self, texts: list[str]) -> list[np.ndarray]: ...

    def embed_query(self, text: str) -> np.ndarray: ...


class Reranker(Protocol):
    name: str

    def score(self, query: str, texts: list[str]) -> list[float]: ...


class HashEmbedder:
    """Feature hashing of stemmed unigrams + bigrams into a fixed-size, L2-normalised vector."""

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim
        self.model_id = f"hash-v1-{dim}"

    def _vector(self, text: str) -> np.ndarray:
        tokens = lexical_tokens(text)
        features = Counter(tokens + [f"{a}_{b}" for a, b in pairwise(tokens)])
        vec = np.zeros(self.dim, dtype=np.float32)
        for feature, count in features.items():
            digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
            h = int.from_bytes(digest, "little")
            vec[h % self.dim] += (1.0 if (h >> 63) & 1 else -1.0) * (1.0 + math.log(count))
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm else vec

    def embed_documents(self, texts: list[str]) -> list[np.ndarray]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> np.ndarray:
        return self._vector(text)


class FastEmbedEmbedder:
    def __init__(self, model_name: str, cache_dir: str | None = None, threads: int | None = None) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name=model_name, cache_dir=cache_dir, threads=threads)
        self.model_id = f"fastembed:{model_name}"
        self.dim = int(self._model.embedding_size)

    def embed_documents(self, texts: list[str]) -> list[np.ndarray]:
        return [np.asarray(v, dtype=np.float32) for v in self._model.passage_embed(texts, batch_size=32)]

    def embed_query(self, text: str) -> np.ndarray:
        return np.asarray(next(iter(self._model.query_embed(text))), dtype=np.float32)


class OverlapReranker:
    """Scores by query-term coverage (with a bonus for table chunks containing numbers). Deterministic."""

    name = "overlap"

    def score(self, query: str, texts: list[str]) -> list[float]:
        q = set(lexical_tokens(query))
        if not q:
            return [0.0] * len(texts)
        scores = []
        for text in texts:
            tokens = set(lexical_tokens(text))
            coverage = len(q & tokens) / len(q)
            scores.append(coverage + (0.05 if "|" in text and re.search(r"\d", text) else 0.0))
        return scores


RERANK_BATCH = 1


class FastEmbedReranker:
    name = "cross-encoder"

    def __init__(self, model_name: str, cache_dir: str | None = None, threads: int | None = None) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self._model = TextCrossEncoder(model_name=model_name, cache_dir=cache_dir, threads=threads)
        self.name = f"cross-encoder:{model_name}"

    def score(self, query: str, texts: list[str]) -> list[float]:
        # One pair at a time. With real annual-report chunks (up to the 512-token limit), batches of 4 or 16 made
        # ONNX Runtime's arena grow by ~175 MB per padded batch shape and OOM-killed the 512 MB Render instance;
        # batch 1 adds ~40 MB and is no slower (no padding). Measured 2026-12-17, see docs/lessons.md.
        return [float(s) for s in self._model.rerank(query, texts, batch_size=RERANK_BATCH)]


@lru_cache(maxsize=4)
def _fastembed_embedder(model: str, cache_dir: str | None, threads: int | None) -> FastEmbedEmbedder:
    return FastEmbedEmbedder(model, cache_dir, threads)


@lru_cache(maxsize=4)
def _fastembed_reranker(model: str, cache_dir: str | None, threads: int | None) -> FastEmbedReranker:
    return FastEmbedReranker(model, cache_dir, threads)


def get_embedder(settings: Settings) -> Embedder:
    if settings.embedder == "hash":
        return HashEmbedder(settings.embedding_dim)
    return _fastembed_embedder(settings.embedding_model, settings.model_cache_dir, settings.onnx_threads)


def get_reranker(settings: Settings, override: str | None = None) -> Reranker | None:
    kind = override or settings.reranker
    if kind == "none":
        return None
    if kind == "overlap":
        return OverlapReranker()
    return _fastembed_reranker(settings.reranker_model, settings.model_cache_dir, settings.onnx_threads)
