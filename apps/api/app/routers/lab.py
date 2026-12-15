"""Practical Learning Lab: inspect what the real pipeline does to a piece of text.

Every value returned here is computed by the same local components the pipeline uses (the
pinned BGE-M3 tokenizer files and the local embedding service). Nothing is estimated from
character or word counts, and nothing leaves the deployment. These endpoints never read or
store documents, so they need no document permissions beyond being signed in with
`search.execute`.
"""
from __future__ import annotations

import math
import time

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator

from shared.config import get_settings
from shared.embeddings_client import EmbeddingServiceError, get_embedding_client
from shared.text import normalize_text

from ..deps import RequestCtx, rate_limit, require
from ..errors import ApiError
from .chunking import _counter

router = APIRouter(prefix="/api/v1/lab", tags=["lab"])

PGVECTOR_HEADER_BYTES = 8  # varlena header (4) + dimension (2) + unused (2)

TOKENIZER_NOTES = [
    "A token ID is the position of a piece in the tokenizer vocabulary (model.vocab in tokenizer.json). "
    "It identifies the piece; it is not a meaning and not an embedding.",
    "A vocabulary score is the log probability the Unigram model learned for that piece. The tokenizer picks the "
    "segmentation whose pieces have the highest total score. It is not a similarity score.",
    "The embedding model turns the whole sequence of token IDs into one 1,024-number vector. Token IDs, token scores "
    "and vector values are three different things.",
    "'▁' (U+2581) marks a piece that starts a new word (it replaces the space before it).",
]


class TokenizeBody(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    add_special_tokens: bool = True


class EmbedBody(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=2, description="One text, or two to compare with cosine similarity")
    preview_values: int = Field(8, ge=1, le=64)

    @field_validator("texts")
    @classmethod
    def _non_empty(cls, v: list[str]) -> list[str]:
        if any(not t.strip() or len(t) > 4000 for t in v):
            raise ValueError("each text must be 1 to 4,000 characters")
        return v


def _tokenizer_meta(counter) -> dict:  # noqa: ANN001
    return {"name": "BAAI/bge-m3", "revision": counter.revision, "files": "tokenizer.json (local, read-only)"}


@router.post("/tokenize", summary="Tokenizer Inspector: real BGE-M3 segmentation, token IDs and Unigram scores")
def tokenize(body: TokenizeBody, ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    rate_limit(ctx.principal, "lab", get_settings().rate_limit_search_per_min)
    counter = _counter()
    t0 = time.perf_counter()
    info = counter.inspect(body.text, add_special_tokens=body.add_special_tokens)
    elapsed = round((time.perf_counter() - t0) * 1000, 2)
    return {
        "original_text": body.text,
        "pipeline_normalized_text": normalize_text(body.text),
        "tokenizer_normalized_text": info["normalized_text"],
        "character_count": len(body.text),
        "whitespace_word_count": len(body.text.split()),
        "word_count_note": "Words separated by spaces. Khmer is written without spaces, so this is not a word count "
                           "for Khmer and it is never used as a token count.",
        "tokens": info["tokens"],
        "token_count": info["token_count"],
        "content_token_count": info["content_token_count"],
        "special_token_count": info["special_token_count"],
        "segmentation_log_probability": info["segmentation_log_probability"],
        "tokenizer": {**_tokenizer_meta(counter), "model_type": info["model_type"],
                      "vocabulary_size": info["vocabulary_size"], "special_tokens": info["special_tokens"]},
        "elapsed_ms": elapsed,
        "notes": TOKENIZER_NOTES,
    }


def _norm(v: list[float]) -> float:
    return math.sqrt(sum(x * x for x in v))


@router.post("/embed", summary="Embedding Inspector: local BGE-M3 vector facts and cosine similarity")
def embed(body: EmbedBody, ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    rate_limit(ctx.principal, "lab", get_settings().rate_limit_search_per_min)
    t0 = time.perf_counter()
    try:
        batch = get_embedding_client().embed(body.texts, retries=1)
    except EmbeddingServiceError as exc:
        raise ApiError(503, "embedding_unavailable", f"The local embedding service failed: {exc}") from exc
    elapsed = round((time.perf_counter() - t0) * 1000, 1)
    dim = batch.dimension
    items = []
    for text_, vec, tokens in zip(body.texts, batch.vectors, batch.token_counts, strict=True):
        if len(vec) != dim or not all(math.isfinite(x) for x in vec):
            raise ApiError(502, "invalid_vector", "The embedding service returned an invalid vector")
        items.append({
            "text": text_, "input_token_count": tokens, "dimensions": len(vec), "norm": round(_norm(vec), 6),
            "first_values": [round(x, 6) for x in vec[: body.preview_values]],
            "min": round(min(vec), 6), "max": round(max(vec), 6), "mean": round(sum(vec) / len(vec), 6),
        })
    comparison = None
    if len(batch.vectors) == 2:
        a, b = batch.vectors
        cos = sum(x * y for x, y in zip(a, b, strict=True)) / (_norm(a) * _norm(b))
        comparison = {"cosine_similarity": round(cos, 6), "cosine_distance": round(1 - cos, 6),
                      "note": "pgvector's <=> operator returns cosine distance; similarity = 1 - distance."}
    return {
        "model": {"name": "BAAI/bge-m3", "key": batch.model, "revision": batch.revision, "normalization": batch.normalization,
                  "device": "cpu (local container, no network egress)"},
        "data_type": "float32 in the model and in pgvector; JSON numbers in this response",
        "items": items,
        "comparison": comparison,
        "embedding_latency_ms": batch.latency_ms,
        "round_trip_ms": elapsed,
        "storage_estimate": {
            "raw_float32_bytes": dim * 4,
            "pgvector_value_bytes": 4 * dim + PGVECTOR_HEADER_BYTES,
            "formula": f"raw = {dim} x 4 bytes; pgvector value = 4 x {dim} + 8 bytes",
            "note": "Per vector, before row overhead, TOAST and the HNSW index. Administrators see the measured "
                    "table and index sizes under Administration > System.",
        },
        "input_token_note": "Counted by the embedding service with its tokenizer, including the <s> and </s> special tokens.",
    }
