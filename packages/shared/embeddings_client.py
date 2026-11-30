"""Client for the local rag-embedding service, plus a LangChain `Embeddings` adapter.

The adapter lets LangChain components (retrievers, future Phase 2 chains) use the same local
BGE-M3 vectors without any hosted API.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from functools import lru_cache

import httpx
from langchain_core.embeddings import Embeddings

from .config import get_settings


class EmbeddingServiceError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass
class EmbeddingBatch:
    vectors: list[list[float]]
    token_counts: list[int]
    model: str
    revision: str
    dimension: int
    normalization: str
    latency_ms: float


class EmbeddingClient:
    def __init__(self, base_url: str | None = None, timeout_s: float | None = None):
        s = get_settings()
        self.base_url = (base_url or s.embedding_url).rstrip("/")
        self.model_key = s.embed_model_key
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout_s or s.embed_timeout_s, connect=5.0),
            trust_env=False,  # never route document text through an environment proxy
        )

    def models(self) -> dict:
        r = self._client.get("/v1/models")
        r.raise_for_status()
        return r.json()["data"][0]

    def ready(self) -> bool:
        try:
            return self._client.get("/ready", timeout=3.0).status_code == 200
        except httpx.HTTPError:
            return False

    def embed(self, texts: list[str], retries: int = 3) -> EmbeddingBatch:
        last: Exception | None = None
        for attempt in range(retries):
            try:
                r = self._client.post(
                    "/v1/embeddings", json={"input": texts, "model": self.model_key, "normalize": True}
                )
                if r.status_code in (503, 504) and attempt < retries - 1:
                    time.sleep(2 * (attempt + 1))
                    continue
                if r.status_code >= 400:
                    err = r.json().get("error", {}) if r.headers.get("content-type", "").startswith("application/json") else {}
                    raise EmbeddingServiceError(err.get("message", r.text[:200]), r.status_code, err.get("code"))
                body = r.json()
                return EmbeddingBatch(
                    vectors=[d["embedding"] for d in body["data"]],
                    token_counts=[d["token_count"] for d in body["data"]],
                    model=body["model"],
                    revision=body["revision"],
                    dimension=body["dimension"],
                    normalization=body["normalization"],
                    latency_ms=body.get("latency_ms", 0.0),
                )
            except httpx.HTTPError as exc:
                last = exc
                time.sleep(2 * (attempt + 1))
        raise EmbeddingServiceError(f"embedding service unreachable: {type(last).__name__}")

    def embed_query(self, text: str) -> EmbeddingBatch:
        return self.embed([text])


@lru_cache
def get_embedding_client() -> EmbeddingClient:
    return EmbeddingClient()


class LocalEmbeddings(Embeddings):
    """LangChain Embeddings backed by the local rag-embedding container (BGE-M3, CPU)."""

    def __init__(self, client: EmbeddingClient | None = None, batch_size: int = 16):
        self.client = client or get_embedding_client()
        self.batch_size = batch_size

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            out.extend(self.client.embed(texts[i : i + self.batch_size]).vectors)
        return out

    def embed_query(self, text: str) -> list[float]:
        return self.client.embed_query(text).vectors[0]
