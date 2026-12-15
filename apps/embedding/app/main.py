"""rag-embedding: local CPU embedding API (BGE-M3 dense vectors).

Endpoints:
  GET  /health          liveness
  GET  /ready           readiness (model loaded and verified)
  GET  /v1/models       model metadata (name, revision, dimension)
  POST /v1/embeddings   single or batch embedding
  POST /v1/tokenize     token counts with the model tokenizer
  GET  /metrics         Prometheus metrics (internal network only)

Document text is never logged.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field, field_validator

from .config import settings
from .model import EmbeddingModel, ModelNotReady


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)),
                "level": record.levelname.lower(),
                "logger": record.name,
                "msg": record.getMessage(),
                "service": "rag-embedding",
            }
        )


_handler = logging.StreamHandler(sys.stdout)
_handler.setFormatter(_JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[_handler], force=True)
log = logging.getLogger("rag.embedding")

REQUESTS = Counter("rag_embedding_requests_total", "Embedding requests", ["endpoint", "status"])
TEXTS = Counter("rag_embedding_texts_total", "Texts embedded")
TOKENS = Counter("rag_embedding_tokens_total", "Tokens embedded")
LATENCY = Histogram(
    "rag_embedding_latency_seconds", "Embedding latency", buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120)
)
IN_FLIGHT = Gauge("rag_embedding_in_flight", "Embedding requests in progress")
READY = Gauge("rag_embedding_model_ready", "1 when the model is loaded")

model = EmbeddingModel(settings)
_semaphore: asyncio.Semaphore | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _semaphore
    _semaphore = asyncio.Semaphore(max(1, settings.max_concurrency))
    threading.Thread(target=model.load, name="model-loader", daemon=True).start()
    yield


app = FastAPI(title="KESSOR RAG Lab Embedding Service", version="1.0.0", lifespan=lifespan, docs_url="/docs")


class EmbeddingRequest(BaseModel):
    input: str | list[str]
    model: str | None = Field(default=None, description="Model key; defaults to the loaded model.")
    normalize: bool = True
    truncate: bool = Field(default=False, description="Truncate over-length input instead of rejecting it.")

    @field_validator("input")
    @classmethod
    def _non_empty(cls, v: str | list[str]) -> str | list[str]:
        items = [v] if isinstance(v, str) else v
        if not items:
            raise ValueError("input must contain at least one text")
        if any(not isinstance(t, str) or not t.strip() for t in items):
            raise ValueError("input texts must be non-empty strings")
        return v


class TokenizeRequest(BaseModel):
    input: list[str] = Field(min_length=1, max_length=512)


def _model_payload() -> dict:
    info = model.info
    return {
        "id": settings.model_key,
        "object": "model",
        "name": info.name if info else None,
        "revision": settings.revision,
        "dimension": info.dimension if info else None,
        "max_tokens": settings.max_tokens,
        "normalization": "l2",
        "pooling": info.pooling if info else None,
        "device": "cpu",
        "loaded": model.ready,
        "weights_sha256": info.weights_sha256 if info else None,
    }


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "rag-embedding"}


@app.get("/ready")
def ready():
    READY.set(1 if model.ready else 0)
    if model.ready:
        return {"status": "ready", "model": _model_payload()}
    return JSONResponse(
        status_code=503,
        content={"status": "loading" if not model.load_error else "error", "error": model.load_error},
    )


@app.get("/v1/models")
def models() -> dict:
    return {"object": "list", "data": [_model_payload()]}


@app.get("/metrics")
def metrics() -> Response:
    READY.set(1 if model.ready else 0)
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


@app.exception_handler(HTTPException)
async def _http_exc(_: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content={"error": detail})


@app.post("/v1/tokenize")
async def tokenize(req: TokenizeRequest) -> dict:
    if not model.ready:
        raise _error(503, "model_not_ready", "Model is not loaded yet.")
    counts = await asyncio.to_thread(model.count_tokens, req.input)
    return {"model": settings.model_key, "data": [{"index": i, "token_count": c} for i, c in enumerate(counts)]}


@app.post("/v1/embeddings")
async def embeddings(req: EmbeddingRequest) -> dict:
    if req.model and req.model != settings.model_key:
        REQUESTS.labels("embeddings", "400").inc()
        raise _error(400, "unknown_model", f"Model '{req.model}' is not served here.")
    if not model.ready:
        REQUESTS.labels("embeddings", "503").inc()
        raise _error(503, "model_not_ready", "Model is not loaded yet.")
    texts = [req.input] if isinstance(req.input, str) else list(req.input)
    if len(texts) > settings.max_batch_items:
        REQUESTS.labels("embeddings", "413").inc()
        raise _error(413, "batch_too_large", f"At most {settings.max_batch_items} texts per request.")
    if any(len(t) > settings.max_input_chars for t in texts):
        REQUESTS.labels("embeddings", "413").inc()
        raise _error(413, "input_too_long", f"Each text must be at most {settings.max_input_chars} characters.")

    assert _semaphore is not None
    try:
        await asyncio.wait_for(_semaphore.acquire(), timeout=settings.queue_timeout_s)
    except TimeoutError:
        REQUESTS.labels("embeddings", "503").inc()
        raise _error(503, "busy", "Embedding service is at its concurrency limit; retry later.") from None
    IN_FLIGHT.inc()
    started = time.perf_counter()
    try:
        counts = await asyncio.to_thread(model.count_tokens, texts)
        over = [i for i, c in enumerate(counts) if c > settings.max_tokens]
        if over and not req.truncate:
            REQUESTS.labels("embeddings", "422").inc()
            raise _error(
                422,
                "token_limit_exceeded",
                f"Inputs {over[:10]} exceed {settings.max_tokens} tokens. Use smaller chunks or truncate=true.",
            )
        try:
            vectors = await asyncio.wait_for(
                asyncio.to_thread(model.encode, texts, req.normalize), timeout=settings.request_timeout_s
            )
        except TimeoutError:
            REQUESTS.labels("embeddings", "504").inc()
            raise _error(504, "timeout", "Embedding request timed out.") from None
        except ModelNotReady:
            raise _error(503, "model_not_ready", "Model is not loaded yet.") from None
    finally:
        IN_FLIGHT.dec()
        _semaphore.release()

    elapsed = time.perf_counter() - started
    LATENCY.observe(elapsed)
    TEXTS.inc(len(texts))
    TOKENS.inc(sum(min(c, settings.max_tokens) for c in counts))
    REQUESTS.labels("embeddings", "200").inc()
    info = model.info
    log.info("embedded batch items=%d tokens=%d latency_ms=%d", len(texts), sum(counts), int(elapsed * 1000))
    return {
        "object": "list",
        "model": settings.model_key,
        "model_name": info.name if info else None,
        "revision": settings.revision,
        "dimension": int(vectors.shape[1]),
        "normalization": "l2" if req.normalize else "none",
        "data": [
            {"object": "embedding", "index": i, "embedding": vectors[i].tolist(), "token_count": counts[i]}
            for i in range(len(texts))
        ],
        "usage": {"total_tokens": int(sum(counts))},
        "latency_ms": round(elapsed * 1000, 1),
    }
