"""Helpers shared by worker tasks."""
from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session

from shared.db import TenantContext, tenant_session
from shared.jobs import add_event
from shared.logging_setup import get_logger
from shared.models import Document, IngestionJob, utcnow

log = get_logger("rag.worker")


def ctx_for(org_id: str) -> TenantContext:
    # The worker DB role is restricted to the organization in app.org_id by RLS.
    return TenantContext(org_id=uuid.UUID(org_id))


@contextmanager
def org_session(org_id: str) -> Iterator[Session]:
    with tenant_session(ctx_for(org_id)) as s:
        yield s


def finish_job(org_id: str, job_id: str, status: str, *, error_code: str | None = None, error: str | None = None,
               result: dict | None = None, doc_status: str | None = None, doc_detail: str | None = None) -> None:
    with org_session(org_id) as s:
        job = s.get(IngestionJob, uuid.UUID(job_id))
        if job is None:
            return
        job.status, job.finished_at, job.updated_at = status, utcnow(), utcnow()
        if status == "succeeded":
            job.progress, job.stage = 100, "done"
        job.error_code, job.error_message = error_code, (error or None) and error[:1000]
        if result:
            job.result = {**(job.result or {}), **result}
        add_event(s, job, f"Job {status}" + (f": {error_code}" if error_code else ""),
                  level="error" if status == "failed" else "info", stage=job.stage)
        if doc_status and job.document_id:
            doc = s.get(Document, job.document_id)
            if doc is not None and doc.deleted_at is None:
                doc.status, doc.status_detail, doc.updated_at = doc_status, doc_detail, utcnow()
    log.info("job finished", job_id=job_id, status=status, error_code=error_code)
