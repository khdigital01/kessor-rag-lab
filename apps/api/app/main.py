"""AskBase API (Phase 1: knowledge processing and retrieval, no LLM)."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from shared.config import get_settings
from shared.logging_setup import configure_logging

from .errors import ErrorResponse, install_error_handlers
from .observability import install_observability
from .routers import admin, auth, chunking, chunks, documents, evaluations, knowledge_bases, lab, llm, operations, search, system

settings = get_settings()
configure_logging(settings.service_name, settings.log_level)

app = FastAPI(
    title="AskBase API",
    version="1.0.0",
    description=(
        "Private knowledge processing and retrieval for your organization. Phase 1 covers ingestion, "
        "chunking, local embeddings, pgvector storage, semantic/keyword/hybrid search and retrieval evaluation. "
        "Phase 2 adds an optional, policy-gated answer step (retrieval_only by default; local or external models only "
        "when an administrator enables them). Authenticate with the browser session cookie (local sign-in or single sign-on) or an OIDC bearer token."
    ),
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
install_observability(app)
install_error_handlers(app)

for r in (auth, knowledge_bases, documents, chunking, chunks, search, lab, llm, evaluations, operations, system, admin):
    app.include_router(r.router)


@app.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    """Prometheus metrics. Served on the internal network only (the proxy does not route /metrics)."""
    from .metrics import refresh_gauges

    refresh_gauges()
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
