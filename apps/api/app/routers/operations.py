"""Embedding models and jobs, processing jobs (retry/cancel), connectors."""
from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from connectors.base import ConnectorError, ConnectorNotConfigured
from connectors.implementations import build_connector
from security.ssrf import SSRFBlocked
from shared.celery_client import TASK_CONNECTOR_SYNC, TASK_EMBED, TASK_PROCESS_VERSION, enqueue, get_celery
from shared.config import get_settings
from shared.constants import CONNECTOR_TYPES
from shared.embeddings_client import get_embedding_client
from shared.jobs import add_event, create_job
from shared.models import (
    Connector,
    ConnectorSyncRun,
    Document,
    EmbeddingJob,
    EmbeddingModel,
    IngestionJob,
    ProcessingEvent,
    utcnow,
)

from ..common import Pagination, get_kb, idempotent, iso, job_out, page
from ..deps import RequestCtx, require
from ..errors import bad_request, conflict, not_found

router = APIRouter(tags=["operations"])


# ------------------------------------------------------------------ embedding models and jobs
@router.get("/api/v1/embedding-models", summary="Registered embedding models and service status")
def embedding_models(ctx: RequestCtx = Depends(require("knowledge.read"))) -> list[dict]:
    client = get_embedding_client()
    try:
        service = client.models()
    except Exception:  # noqa: BLE001
        service = None
    out = []
    for m in ctx.db.scalars(select(EmbeddingModel).order_by(EmbeddingModel.key)).all():
        vectors = ctx.db.scalar(text_count(), {"m": m.id})
        out.append({"id": m.id, "key": m.key, "model_name": m.model_name, "revision": m.revision, "dimension": m.dimension,
                    "normalization": m.normalization, "distance_metric": m.distance_metric, "max_tokens": m.max_tokens,
                    "pooling": m.pooling, "is_active": m.is_active, "provider": m.provider, "vectors": vectors,
                    "service": {"reachable": service is not None, "loaded": bool(service and service.get("loaded")),
                                "revision_matches": bool(service and service.get("revision") == m.revision),
                                "device": service.get("device") if service else None}})
    return out


def text_count():  # noqa: ANN201
    from sqlalchemy import text

    return text("SELECT count(*) FROM chunk_embeddings WHERE model_id = :m")


@router.get("/api/v1/embedding-jobs", summary="Embedding jobs")
def embedding_jobs(p: Pagination = Depends(), ctx: RequestCtx = Depends(require("knowledge.read"))) -> dict:
    total = ctx.db.scalar(select(func.count()).select_from(EmbeddingJob))
    rows = ctx.db.execute(select(EmbeddingJob, IngestionJob, Document.title, EmbeddingModel.key)
                          .join(IngestionJob, IngestionJob.id == EmbeddingJob.job_id)
                          .outerjoin(Document, Document.id == EmbeddingJob.document_id)
                          .join(EmbeddingModel, EmbeddingModel.id == EmbeddingJob.model_id)
                          .order_by(EmbeddingJob.created_at.desc()).limit(p.limit).offset(p.offset)).all()
    items = [{"id": e.id, "job_id": e.job_id, "document_id": e.document_id, "document_title": title, "chunk_set_id": e.chunk_set_id,
              "model": key, "status": j.status, "stage": j.stage, "progress": j.progress, "total_chunks": e.total_chunks,
              "embedded_chunks": e.embedded_chunks, "reused_chunks": e.reused_chunks, "failed_chunks": e.failed_chunks,
              "publish_on_complete": e.publish_on_complete, "duration_ms": e.duration_ms, "error": j.error_message,
              "created_at": iso(e.created_at), "finished_at": iso(e.finished_at)} for e, j, title, key in rows]
    return page(items, total, p)


# ------------------------------------------------------------------ jobs
@router.get("/api/v1/jobs", summary="Processing jobs")
def list_jobs(status: str | None = Query(None, max_length=16), job_type: str | None = Query(None, max_length=32),
              document_id: uuid.UUID | None = None, p: Pagination = Depends(),
              ctx: RequestCtx = Depends(require("knowledge.read"))) -> dict:
    stmt = select(IngestionJob)
    if status:
        stmt = stmt.where(IngestionJob.status == status)
    if job_type:
        stmt = stmt.where(IngestionJob.job_type == job_type)
    if document_id:
        stmt = stmt.where(IngestionJob.document_id == document_id)
    total = ctx.db.scalar(select(func.count()).select_from(stmt.subquery()))
    jobs = ctx.db.scalars(stmt.order_by(IngestionJob.created_at.desc()).limit(p.limit).offset(p.offset)).all()
    titles = dict(ctx.db.execute(select(Document.id, Document.title).where(Document.id.in_([j.document_id for j in jobs if j.document_id]))).all())
    return page([{**job_out(j), "document_title": titles.get(j.document_id)} for j in jobs], total, p)


@router.get("/api/v1/jobs/{job_id}", summary="Job details and log")
def get_job(job_id: uuid.UUID, ctx: RequestCtx = Depends(require("knowledge.read"))) -> dict:
    j = ctx.db.get(IngestionJob, job_id)
    if j is None:
        raise not_found("Job")
    events = ctx.db.scalars(select(ProcessingEvent).where(ProcessingEvent.job_id == j.id).order_by(ProcessingEvent.created_at)).all()
    return {**job_out(j), "events": [{"level": e.level, "stage": e.stage, "message": e.message, "data": e.data,
                                      "created_at": iso(e.created_at)} for e in events]}


TASK_FOR = {"ingest": TASK_PROCESS_VERSION, "embed": TASK_EMBED, "connector_sync": TASK_CONNECTOR_SYNC}


@router.post("/api/v1/jobs/{job_id}/retry", summary="Retry a failed or cancelled job")
def retry_job(job_id: uuid.UUID, ctx: RequestCtx = Depends(require("document.upload"))) -> dict:
    j = ctx.db.get(IngestionJob, job_id)
    if j is None:
        raise not_found("Job")
    if j.status not in ("failed", "cancelled"):
        raise conflict("not_retryable", f"Job is {j.status}")
    if j.job_type not in TASK_FOR:
        raise bad_request("not_retryable", f"{j.job_type} jobs cannot be retried")
    if j.error_code == "malware_detected":
        raise conflict("not_retryable", "Quarantined files cannot be reprocessed")
    j.status, j.cancel_requested, j.error_code, j.error_message, j.finished_at = "queued", False, None, None, None
    j.max_attempts = j.attempts + 3
    if j.job_type == "embed":
        ej = ctx.db.scalar(select(EmbeddingJob).where(EmbeddingJob.job_id == j.id))
        if ej:
            ej.status, ej.error_message = "queued", None
    add_event(ctx.db, j, "Retry requested", stage="queued")
    ctx.audit("job.retry", "job", j.id)
    ctx.db.commit()
    enqueue(TASK_FOR[j.job_type], str(ctx.org_id), str(j.id))
    return job_out(j)


@router.post("/api/v1/jobs/{job_id}/cancel", summary="Cancel a queued or running job")
def cancel_job(job_id: uuid.UUID, ctx: RequestCtx = Depends(require("document.upload"))) -> dict:
    j = ctx.db.get(IngestionJob, job_id)
    if j is None:
        raise not_found("Job")
    if j.status not in ("queued", "running"):
        raise conflict("not_cancellable", f"Job is {j.status}")
    j.cancel_requested = True
    if j.status == "queued":
        j.status, j.finished_at = "cancelled", utcnow()
        if j.celery_task_id:
            get_celery().control.revoke(j.celery_task_id)
    add_event(ctx.db, j, "Cancellation requested", level="warning")
    ctx.audit("job.cancel", "job", j.id)
    ctx.db.commit()
    return job_out(j)


# ------------------------------------------------------------------ connectors
class ConnectorIn(BaseModel):
    kb_id: uuid.UUID
    name: str = Field(min_length=2, max_length=120)
    connector_type: Literal["external_kb", "ticket_system", "s3", "website", "rest_api", "database", "fixture"]
    config: dict[str, Any] = Field(default_factory=dict)
    secret_ref: str | None = Field(None, max_length=120, pattern=r"^[A-Za-z0-9_.-]+$",
                                   description="Name of a mounted secret file (/run/secrets/<name>); never the secret itself")
    permission_mapping: dict[str, Any] = Field(default_factory=dict)
    default_classification: Literal["public", "internal", "confidential", "restricted"] = "internal"
    sync_interval_minutes: int | None = Field(None, ge=5, le=10080)
    enabled: bool = True


class SyncIn(BaseModel):
    mode: Literal["full", "incremental"] = "incremental"


def _conn_out(c: Connector) -> dict:
    return {"id": c.id, "kb_id": c.kb_id, "name": c.name, "connector_type": c.connector_type, "config": c.config,
            "secret_ref": c.secret_ref, "permission_mapping": c.permission_mapping, "default_classification": c.default_classification,
            "sync_interval_minutes": c.sync_interval_minutes, "enabled": c.enabled, "last_sync_at": iso(c.last_sync_at),
            "last_sync_status": c.last_sync_status, "created_at": iso(c.created_at)}


def _validate_connector(body: ConnectorIn) -> str | None:
    s = get_settings()
    if body.connector_type == "fixture":
        # Fixture files live in the worker container; the API only checks the path format.
        path = str(body.config.get("path", ""))
        if not path or ".." in path or path.startswith("/") or not all(c.isalnum() or c in "-_/" for c in path):
            raise bad_request("invalid_connector_config", "Fixture path must be a relative directory name")
        return None
    hosts = tuple(h.strip() for h in s.connector_allowed_hosts.split(",") if h.strip())
    try:
        build_connector(body.connector_type, body.config, None, fixture_root=s.connector_fixture_dir, allowed_hosts=hosts,
                        allow_private=s.connector_allow_private_networks).validate_config()
    except ConnectorNotConfigured as exc:
        return str(exc)
    except (ConnectorError, SSRFBlocked, ValueError) as exc:
        raise bad_request("invalid_connector_config", str(exc)) from exc
    return None


@router.get("/api/v1/connectors", summary="Connectors", tags=["connectors"])
def list_connectors(ctx: RequestCtx = Depends(require("knowledge.read"))) -> dict:
    rows = ctx.db.scalars(select(Connector).order_by(Connector.name)).all()
    return {"items": [_conn_out(c) for c in rows], "types": list(CONNECTOR_TYPES)}


@router.post("/api/v1/connectors", status_code=201, summary="Create a connector", tags=["connectors"])
def create_connector(body: ConnectorIn, ctx: RequestCtx = Depends(require("connector.manage"))) -> dict:
    get_kb(ctx, body.kb_id, "write")
    if body.default_classification == "restricted" and not body.permission_mapping.get("default_acl_roles"):
        raise bad_request("acl_required", "Restricted connectors need default_acl_roles in the permission mapping")
    warning = _validate_connector(body)

    def run() -> dict:
        c = Connector(org_id=ctx.org_id, created_by=ctx.user_id, **body.model_dump())
        ctx.db.add(c)
        ctx.db.flush()
        ctx.audit("connector.create", "connector", c.id, details={"type": body.connector_type})
        ctx.db.commit()
        return {**_conn_out(c), "warning": warning}

    return idempotent(ctx, "connector.create", body.model_dump(), run)


@router.post("/api/v1/connectors/{connector_id}/sync", status_code=202, summary="Start a sync", tags=["connectors"])
def sync_connector(connector_id: uuid.UUID, body: SyncIn | None = None, ctx: RequestCtx = Depends(require("connector.manage"))) -> dict:
    body = body or SyncIn()
    c = ctx.db.get(Connector, connector_id)
    if c is None:
        raise not_found("Connector")
    if not c.enabled:
        raise conflict("connector_disabled", "Connector is disabled")
    busy = ctx.db.scalar(select(IngestionJob.id).where(IngestionJob.connector_id == c.id, IngestionJob.status.in_(("queued", "running"))))
    if busy:
        raise conflict("sync_in_progress", "A sync is already running", {"job_id": str(busy)})
    job = create_job(ctx.db, ctx.org_id, "connector_sync", created_by=ctx.user_id, connector_id=c.id, params={"mode": body.mode})
    ctx.audit("connector.sync", "connector", c.id, details={"mode": body.mode})
    ctx.db.commit()
    enqueue(TASK_CONNECTOR_SYNC, str(ctx.org_id), str(job.id))
    return job_out(job)


@router.get("/api/v1/connectors/{connector_id}/runs", summary="Sync history", tags=["connectors"])
def connector_runs(connector_id: uuid.UUID, ctx: RequestCtx = Depends(require("knowledge.read"))) -> list[dict]:
    rows = ctx.db.scalars(select(ConnectorSyncRun).where(ConnectorSyncRun.connector_id == connector_id)
                          .order_by(ConnectorSyncRun.started_at.desc()).limit(50)).all()
    return [{"id": r.id, "job_id": r.job_id, "mode": r.mode, "status": r.status, "items_seen": r.items_seen,
             "items_created": r.items_created, "items_updated": r.items_updated, "items_unchanged": r.items_unchanged,
             "items_deleted": r.items_deleted, "items_failed": r.items_failed, "error_message": r.error_message,
             "started_at": iso(r.started_at), "finished_at": iso(r.finished_at)} for r in rows]
