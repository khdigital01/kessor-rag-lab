"""Health, dashboard statistics and audit events."""
from __future__ import annotations

import json
import time
import uuid

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text

from shared.config import get_settings
from shared.db import plain_session
from shared.embeddings_client import get_embedding_client
from shared.models import AuditEvent, User
from shared.storage import get_storage

from ..common import Pagination, iso, page
from ..deps import RequestCtx, get_principal, require
from ..errors import ApiError
from ..redis_client import get_broker_redis, get_redis

router = APIRouter(tags=["system"])


def _check(fn) -> dict:  # noqa: ANN001
    t0 = time.perf_counter()
    try:
        detail = fn()
        return {"status": "ok", "latency_ms": round((time.perf_counter() - t0) * 1000, 1), **(detail or {})}
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "error": type(exc).__name__, "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}


def _db() -> dict:
    with plain_session() as s:
        ext = s.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar()
        return {"pgvector": ext}


def _worker_status() -> dict:
    r = get_redis()
    cached = r.get("health:workers")
    if cached:
        return json.loads(cached)
    from shared.celery_client import get_celery

    replies = get_celery().control.ping(timeout=1.0) or []
    queues = {q: get_broker_redis().llen(q) for q in ("ingest", "embed", "maintenance")}
    out = {"workers": len(replies), "queues": queues}
    if not replies:
        out["status"] = "error"
    r.setex("health:workers", 15, json.dumps(out))
    if not replies:
        raise RuntimeError("no workers responded")
    return out


def _embedding_ready(client) -> dict:  # noqa: ANN001
    if not client.ready():
        raise RuntimeError("embedding model not ready")
    m = client.models()
    return {"model": m.get("name"), "revision": (m.get("revision") or "")[:12], "dimension": m.get("dimension")}


def health_checks() -> dict:
    client = get_embedding_client()
    checks = {
        "database": _check(_db),
        "redis": _check(lambda: {"ping": get_redis().ping()}),
        "storage": _check(lambda: {"bucket": get_storage().ping()}),
        "embedding": _check(lambda: _embedding_ready(client)),
        "worker": _check(_worker_status),
    }
    return checks


@router.get("/api/v1/ready", summary="Readiness: database, embedding model and tokenizer can serve searches")
def ready() -> JSONResponse:
    """Unauthenticated readiness probe. Returns only ok/error per dependency, never details."""
    from shared.tokenizer import get_token_counter

    checks = {
        "database": _check(_db)["status"],
        "embedding": _check(lambda: _embedding_ready(get_embedding_client()))["status"],
        "tokenizer": _check(lambda: {"revision": bool(get_token_counter().revision)})["status"],
    }
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse(status_code=200 if ok else 503, content={"status": "ready" if ok else "not_ready", "checks": checks})


@router.get("/api/v1/health", summary="Service health (details for signed-in users)")
def health(request: Request) -> dict:
    try:
        get_principal(request)
        authed = True
    except ApiError:
        authed = False
    db = _check(_db)
    status = "ok" if db["status"] == "ok" else "degraded"
    if not authed:
        return {"status": status}
    checks = health_checks()
    overall = "ok" if all(c["status"] == "ok" for c in checks.values()) else "degraded"
    return {"status": overall, "checks": checks, "version": "1.0.0", "environment": get_settings().environment}


@router.get("/api/v1/stats", summary="Dashboard metrics (scoped to what the caller may see)")
def stats(ctx: RequestCtx = Depends(require("knowledge.read"))) -> dict:
    db = ctx.db
    r = db.execute(text("""
        SELECT
          (SELECT count(*) FROM knowledge_bases WHERE deleted_at IS NULL) AS knowledge_bases,
          (SELECT count(*) FROM documents WHERE deleted_at IS NULL) AS documents,
          (SELECT count(*) FROM documents WHERE deleted_at IS NULL AND status NOT IN ('uploaded','scanning','extracting','failed','quarantined')) AS extracted_documents,
          (SELECT count(*) FROM documents WHERE deleted_at IS NULL AND status = 'indexed') AS indexed_documents,
          (SELECT count(*) FROM documents WHERE deleted_at IS NULL AND status = 'failed') AS failed_documents,
          (SELECT count(*) FROM documents WHERE deleted_at IS NULL AND status = 'quarantined') AS quarantined_documents,
          (SELECT count(DISTINCT s.document_id) FROM chunk_sets s JOIN documents d ON d.id = s.document_id AND d.deleted_at IS NULL
            WHERE s.status IN ('draft','published')) AS chunked_documents
    """)).one()
    c = db.execute(text("""
        SELECT count(*) FILTER (WHERE c.chunk_role <> 'parent') AS total_chunks,
               count(*) FILTER (WHERE c.chunk_role <> 'parent' AND c.review_status = 'approved') AS approved_chunks,
               count(*) FILTER (WHERE c.chunk_role <> 'parent' AND c.review_status IN ('pending','edited')) AS pending_review,
               count(*) FILTER (WHERE c.chunk_role <> 'parent' AND c.embedding_status = 'embedded') AS embedded_chunks,
               count(*) FILTER (WHERE c.published_revision_id IS NOT NULL AND c.chunk_role <> 'parent') AS searchable_chunks
        FROM document_chunks c
        JOIN chunk_sets s ON s.id = c.chunk_set_id AND s.status IN ('draft','published')
        JOIN documents d ON d.id = c.document_id AND d.deleted_at IS NULL
    """)).one()
    vectors = db.execute(text("SELECT count(*) FROM chunk_embeddings")).scalar()
    # Actual BGE-M3 tokens of the searchable (published) chunk revisions the caller can see.
    searchable_tokens = db.execute(text("""
        SELECT coalesce(sum(r.token_count), 0) FROM document_chunks c
        JOIN chunk_revisions r ON r.id = c.published_revision_id
        JOIN documents d ON d.id = c.document_id AND d.deleted_at IS NULL
        WHERE c.chunk_role <> 'parent'""")).scalar()
    perms = ctx.principal.permissions
    # LLM usage: own requests, or the whole organization for auditors. Counts only, never questions.
    org_scope = "audit.read" in perms
    llm_rows = db.execute(text("""
        SELECT mode, status, external_transmission, coalesce(provider, '') = 'mock' AS mock, count(*) AS n
        FROM rag_requests WHERE created_at > now() - interval '30 days' AND (:org OR user_id = :u)
        GROUP BY 1, 2, 3, 4"""), {"org": org_scope, "u": ctx.user_id}).all()
    llm_usage = {"scope": "organization" if org_scope else "own requests", "days": 30,
                 "requests": sum(x.n for x in llm_rows),
                 "by_mode": {m: sum(x.n for x in llm_rows if x.mode == m) for m in ("retrieval_only", "local_llm", "external_llm")},
                 "denied": sum(x.n for x in llm_rows if x.status == "denied"),
                 "external_transmissions": sum(x.n for x in llm_rows if x.external_transmission and not x.mock),
                 "mock_provider_requests": sum(x.n for x in llm_rows if x.mock)}
    security_events = None
    if org_scope:
        se = db.execute(text("""
            SELECT count(*) FILTER (WHERE outcome = 'denied') AS denied,
                   count(*) FILTER (WHERE action LIKE 'llm.%' AND outcome = 'denied') AS llm_denied,
                   count(*) FILTER (WHERE action LIKE 'document.quarantine%') AS quarantined
            FROM audit_events WHERE created_at > now() - interval '30 days'""")).one()
        security_events = {"days": 30, "denied_actions": se.denied, "llm_requests_denied": se.llm_denied,
                           "malware_quarantined": se.quarantined}
    storage = None
    if "system.configure" in perms:
        # Database-wide physical sizes (all organizations), so only for platform operators.
        s = db.execute(text("""
            SELECT pg_database_size(current_database()) AS database_bytes,
                   pg_total_relation_size('chunk_embeddings') AS embeddings_table_bytes,
                   pg_relation_size('chunk_embeddings_hnsw_cosine') AS hnsw_index_bytes,
                   pg_relation_size('chunk_revisions_tsv') AS fulltext_index_bytes,
                   pg_relation_size('chunk_revisions_identifiers') AS identifier_index_bytes""")).one()
        storage = {**dict(s._mapping), "scope": "whole database, all organizations (measured)"}
    jobs = dict(db.execute(text("SELECT status, count(*) FROM ingestion_jobs WHERE created_at > now() - interval '30 days' GROUP BY status")).all())
    recent_searches = db.execute(text("""
        SELECT id, query_text, method, result_count, latency_ms, created_at FROM search_test_runs
        WHERE evaluation_run_id IS NULL AND user_id = :u ORDER BY created_at DESC LIMIT 5"""), {"u": ctx.user_id}).all()
    recent_docs = db.execute(text("""
        SELECT id, title, status, original_filename, updated_at FROM documents WHERE deleted_at IS NULL
        ORDER BY updated_at DESC LIMIT 6""")).all()
    docs = r.documents or 0
    approved = c.approved_chunks or 0
    health = health_checks()
    # Vector storage: 1024 float32 values per vector plus pgvector header and tuple overhead.
    vector_bytes = int(vectors) * (1024 * 4 + 8 + 40)
    return {
        "knowledge_bases": r.knowledge_bases, "documents": docs, "extracted_documents": r.extracted_documents,
        "indexed_documents": r.indexed_documents, "failed_documents": r.failed_documents,
        "quarantined_documents": r.quarantined_documents,
        "total_chunks": c.total_chunks, "approved_chunks": approved, "embedded_chunks": c.embedded_chunks,
        "searchable_chunks": c.searchable_chunks, "pending_review": c.pending_review,
        "failed_jobs": jobs.get("failed", 0), "running_jobs": jobs.get("running", 0), "queued_jobs": jobs.get("queued", 0),
        "vector_count": vectors, "vector_storage_bytes_estimate": vector_bytes,
        "searchable_tokens": int(searchable_tokens),
        "vector_storage": {"raw_float32_bytes": int(vectors) * 1024 * 4, "pgvector_logical_bytes": int(vectors) * (4 * 1024 + 8),
                           "note": "Estimates: raw = dims x 4; pgvector value = 4 x dims + 8. Table, TOAST and index sizes are measured separately."},
        "storage": storage, "llm_usage": llm_usage, "security_events": security_events,
        "pipeline": {
            "extraction_pct": round(100 * r.extracted_documents / docs, 1) if docs else 0.0,
            "chunking_pct": round(100 * r.chunked_documents / r.extracted_documents, 1) if r.extracted_documents else 0.0,
            "review_pct": round(100 * approved / c.total_chunks, 1) if c.total_chunks else 0.0,
            "embedding_coverage_pct": round(100 * c.embedded_chunks / approved, 1) if approved else 0.0,
        },
        "recent_searches": [{"id": x.id, "query": x.query_text, "method": x.method, "result_count": x.result_count,
                             "latency_ms": x.latency_ms, "created_at": iso(x.created_at)} for x in recent_searches],
        "recent_documents": [{"id": x.id, "title": x.title, "status": x.status, "original_filename": x.original_filename,
                              "updated_at": iso(x.updated_at)} for x in recent_docs],
        "health": health,
        "data_notice": "Live values from this deployment, limited to documents you are allowed to see.",
    }


@router.get("/api/v1/audit-events", summary="Audit events")
def audit_events(action: str | None = Query(None, max_length=60), outcome: str | None = Query(None, max_length=16),
                 actor_user_id: uuid.UUID | None = None, p: Pagination = Depends(),
                 ctx: RequestCtx = Depends(require("audit.read"))) -> dict:
    stmt = select(AuditEvent, User.email).outerjoin(User, User.id == AuditEvent.actor_user_id)
    if action:
        stmt = stmt.where(AuditEvent.action.ilike(f"{action}%"))
    if outcome:
        stmt = stmt.where(AuditEvent.outcome == outcome)
    if actor_user_id:
        stmt = stmt.where(AuditEvent.actor_user_id == actor_user_id)
    total = ctx.db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = ctx.db.execute(stmt.order_by(AuditEvent.created_at.desc()).limit(p.limit).offset(p.offset)).all()
    return page([{"id": e.id, "action": e.action, "outcome": e.outcome, "actor_user_id": e.actor_user_id, "actor_email": email,
                  "actor_type": e.actor_type, "resource_type": e.resource_type, "resource_id": e.resource_id,
                  "ip": str(e.ip) if e.ip else None, "request_id": e.request_id, "details": e.details,
                  "created_at": iso(e.created_at)} for e, email in rows], total, p)
