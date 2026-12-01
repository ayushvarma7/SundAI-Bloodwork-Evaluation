"""Embedding providers (ADR-001: local fastembed, no external API key needed)."""
from __future__ import annotations

import hashlib
import math
import os
import re
from functools import lru_cache
from typing import Iterable, Protocol

import numpy as np

from accum import config


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class FastEmbedEmbedder:
    def __init__(self, model: str, cache_dir: str | None = None):
        from fastembed import TextEmbedding

        self.name = f"fastembed:{model}"
        cache_dir = str(config.resolve_path(cache_dir)) if cache_dir else None
        if cache_dir:
            os.environ.setdefault("FASTEMBED_CACHE_PATH", cache_dir)
        self._model = TextEmbedding(model, cache_dir=cache_dir)
        self._memo: dict[str, list[float]] = {}

    def embed(self, texts: list[str]) -> list[list[float]]:
        missing = [t for t in dict.fromkeys(texts) if t not in self._memo]
        if missing:
            for t, v in zip(missing, self._model.embed(missing)):
                v = np.asarray(v, dtype=np.float32)
                self._memo[t] = (v / (np.linalg.norm(v) or 1.0)).tolist()
        return [self._memo[t] for t in texts]


class HashEmbedder:
    """Deterministic character-trigram hashing embedder. Only for tests that must not load a model."""

    def __init__(self, dim: int = 256):
        self.name = f"hash:{dim}"
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = np.zeros(self.dim, dtype=np.float32)
            s = f"  {re.sub(r'[^a-z0-9 ]', ' ', t.lower())}  "
            for i in range(len(s) - 2):
                h = int(hashlib.md5(s[i : i + 3].encode()).hexdigest(), 16)
                v[h % self.dim] += 1.0
            out.append((v / (np.linalg.norm(v) or 1.0)).tolist())
        return out


@lru_cache(maxsize=4)
def _build(provider: str, model: str, cache_dir: str | None) -> Embedder:
    if provider == "fastembed":
        return FastEmbedEmbedder(model, cache_dir)
    if provider == "hash":
        return HashEmbedder()
    raise ValueError(f"unknown embedder provider {provider!r}")


def get_embedder() -> Embedder:
    return _build(
        config.get("embedder.provider", "fastembed"),
        config.get("embedder.model", "BAAI/bge-small-en-v1.5"),
        config.get("embedder.cache_dir"),
    )


def cosine(a: Iterable[float], b: Iterable[float]) -> float:
    a = np.asarray(list(a), dtype=np.float32)
    b = np.asarray(list(b), dtype=np.float32)
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if na == 0 or nb == 0 or math.isnan(na) or math.isnan(nb):
        return 0.0
    return float(a @ b / (na * nb))


class GraphitiEmbedder:
    """Adapter exposing an Embedder through graphiti_core's EmbedderClient interface."""

    def __new__(cls, inner: Embedder):
        from graphiti_core.embedder.client import EmbedderClient

        class _Adapter(EmbedderClient):
            def __init__(self, emb: Embedder):
                self._emb = emb

            async def create(self, input_data):
                text = input_data if isinstance(input_data, str) else " ".join(map(str, input_data))
                return self._emb.embed([text])[0]

            async def create_batch(self, input_data_list):
                return self._emb.embed(list(input_data_list))

        return _Adapter(inner)


class NoRerank:
    """Cross-encoder stand-in: keeps the given order. Graphiti otherwise defaults to OpenAI."""

    def __new__(cls):
        from graphiti_core.cross_encoder.client import CrossEncoderClient

        class _NoRerank(CrossEncoderClient):
            async def rank(self, query, passages):
                n = len(passages)
                return [(p, 1.0 - i / max(n, 1)) for i, p in enumerate(passages)]

        return _NoRerank()
