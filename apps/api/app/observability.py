"""Request ids, structured access logs, Prometheus metrics and optional OpenTelemetry."""
from __future__ import annotations

import re
import time
import uuid

import structlog
from fastapi import FastAPI, Request
from prometheus_client import Counter, Gauge, Histogram

from shared.config import get_settings
from shared.logging_setup import get_logger

log = get_logger("rag.api.access")

HTTP_REQUESTS = Counter("rag_api_http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("rag_api_http_request_seconds", "HTTP latency", ["method", "route"],
                         buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30))
SEARCH_LATENCY = Histogram("rag_search_latency_seconds", "Search latency by method", ["method"],
                           buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5))
SEARCH_RESULTS = Histogram("rag_search_results", "Results returned per search", ["method"], buckets=(0, 1, 3, 5, 10, 20, 50))
JOBS_GAUGE = Gauge("rag_jobs", "Jobs by status (all organizations)", ["status"])
QUEUE_GAUGE = Gauge("rag_queue_length", "Celery queue length", ["queue"])
CHUNKS_GAUGE = Gauge("rag_chunks", "Chunk counts (all organizations)", ["state"])

_RID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def install_observability(app: FastAPI) -> None:
    @app.middleware("http")
    async def _request_context(request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if _RID.match(incoming) else uuid.uuid4().hex
        request.state.request_id = rid
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=rid)
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        finally:
            elapsed = time.perf_counter() - start
            route = request.scope.get("route")
            path = getattr(route, "path", "unmatched")
            HTTP_REQUESTS.labels(request.method, path, str(status)).inc()
            HTTP_LATENCY.labels(request.method, path).observe(elapsed)
            if path not in ("/metrics", "/api/v1/health"):
                log.info("request", method=request.method, route=path, status=status, duration_ms=round(elapsed * 1000, 1))
        response.headers["X-Request-ID"] = rid
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    endpoint = get_settings().otel_endpoint
    if endpoint:
        try:
            from opentelemetry import trace
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            provider = TracerProvider(resource=Resource.create({"service.name": "rag-api"}))
            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")))
            trace.set_tracer_provider(provider)
            # Spans carry route templates and status codes only; request bodies are never recorded.
            FastAPIInstrumentor.instrument_app(app, excluded_urls="metrics,api/v1/health")
            log.info("opentelemetry enabled")
        except Exception as exc:  # noqa: BLE001
            log.warning("opentelemetry disabled", error=type(exc).__name__)
