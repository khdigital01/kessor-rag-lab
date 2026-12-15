"""Scheduled maintenance: connector scheduling, stuck-job recovery, secure purge, retention."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import delete, select, text

from shared.celery_client import TASK_CONNECTOR_SYNC, TASK_PURGE_DOCUMENT, enqueue, enqueue_after_commit
from shared.config import get_settings
from shared.db import plain_session
from shared.jobs import add_event, create_job
from shared.models import (
    ChunkSet,
    Connector,
    Document,
    DocumentSection,
    DocumentVersion,
    IngestionJob,
    Organization,
    SearchTestRun,
    utcnow,
)
from shared.storage import get_storage

from ..celery_app import app
from .common import log, org_session


def _org_ids() -> list[str]:
    with plain_session() as s:
        return [str(i) for i in s.scalars(select(Organization.id)).all()]


@app.task(name=TASK_PURGE_DOCUMENT)
def purge_document(org_id: str, document_id: str) -> None:
    """Secure deletion: remove stored objects, extracted text, chunks, revisions and vectors.
    The document row remains as a tombstone (title, checksum, timestamps) for audit."""
    storage = get_storage()
    with org_session(org_id) as s:
        doc = s.get(Document, uuid.UUID(document_id))
        if doc is None or doc.deleted_at is None or doc.purged_at is not None:
            return
        for prefix in ("originals", "extracted", "quarantine", "quarantined"):
            storage.delete_prefix(f"{prefix}/{org_id}/{document_id}/")
        storage.delete_prefix(f"extracted/{org_id}/{document_id}/")
        for v in s.scalars(select(DocumentVersion).where(DocumentVersion.document_id == doc.id)):
            if v.extraction_artifact_key:
                storage.delete(v.extraction_artifact_key)
            v.extracted_text, v.extraction_artifact_key, v.storage_key, v.quarantine_key = None, None, None, None
        s.execute(delete(DocumentSection).where(DocumentSection.document_id == doc.id))
        s.execute(delete(ChunkSet).where(ChunkSet.document_id == doc.id))  # cascades chunks, revisions, vectors
        doc.purged_at, doc.storage_key = utcnow(), None
    log.info("document purged", document_id=document_id)


@app.task(name="worker.maintenance.purge_due_documents")
def purge_due_documents() -> None:
    cutoff = utcnow() - timedelta(days=get_settings().document_purge_after_days)
    for org in _org_ids():
        with org_session(org) as s:
            ids = s.scalars(select(Document.id).where(Document.deleted_at.is_not(None), Document.deleted_at <= cutoff,
                                                      Document.purged_at.is_(None)).limit(500)).all()
        for d in ids:
            enqueue(TASK_PURGE_DOCUMENT, org, str(d))


@app.task(name="worker.maintenance.schedule_connector_syncs")
def schedule_connector_syncs() -> None:
    now = utcnow()
    for org in _org_ids():
        with org_session(org) as s:
            for c in s.scalars(select(Connector).where(Connector.enabled.is_(True), Connector.sync_interval_minutes.is_not(None))):
                if c.last_sync_at and c.last_sync_at > now - timedelta(minutes=c.sync_interval_minutes):
                    continue
                busy = s.scalar(select(IngestionJob.id).where(IngestionJob.connector_id == c.id,
                                                              IngestionJob.status.in_(("queued", "running"))).limit(1))
                if busy:
                    continue
                job = create_job(s, c.org_id, "connector_sync", connector_id=c.id, params={"mode": "incremental", "scheduled": True})
                c.last_sync_at = now
                s.flush()
                enqueue_after_commit(s, TASK_CONNECTOR_SYNC, org, str(job.id))


@app.task(name="worker.maintenance.recover_stuck_jobs")
def recover_stuck_jobs() -> None:
    cutoff = utcnow() - timedelta(minutes=60)
    for org in _org_ids():
        with org_session(org) as s:
            for job in s.scalars(select(IngestionJob).where(IngestionJob.status == "running", IngestionJob.updated_at < cutoff)):
                job.status, job.error_code, job.error_message, job.finished_at = "failed", "stale", "No progress for 60 minutes", utcnow()
                add_event(s, job, "Marked failed: no progress for 60 minutes (retry available)", level="error")


@app.task(name="worker.maintenance.retention_cleanup")
def retention_cleanup() -> None:
    settings = get_settings()
    cutoff = utcnow() - timedelta(days=settings.search_log_retention_days)
    draft_cutoff = utcnow() - timedelta(days=30)  # discarded drafts are kept 30 days for comparison
    for org in _org_ids():
        with org_session(org) as s:
            s.execute(delete(SearchTestRun).where(SearchTestRun.created_at < cutoff, SearchTestRun.evaluation_run_id.is_(None)))
            # Chat / prompt-preview traces follow the search-log retention (the audit event stays longer).
            s.execute(text("DELETE FROM rag_requests WHERE created_at < :cutoff"), {"cutoff": cutoff})
            s.execute(delete(ChunkSet).where(ChunkSet.status == "discarded", ChunkSet.updated_at < draft_cutoff))
    with plain_session() as s:
        n = s.execute(text("SELECT purge_audit_events(:d)"), {"d": settings.audit_retention_days}).scalar()
    log.info("audit retention applied", deleted=n)
