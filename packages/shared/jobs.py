"""Job bookkeeping helpers shared by the API and the worker."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from .models import IngestionJob, ProcessingEvent, utcnow


class JobCancelled(RuntimeError):
    pass


def create_job(session: Session, org_id: uuid.UUID, job_type: str, *, created_by: uuid.UUID | None = None,
               document_id: uuid.UUID | None = None, document_version_id: uuid.UUID | None = None,
               chunk_set_id: uuid.UUID | None = None, connector_id: uuid.UUID | None = None,
               params: dict[str, Any] | None = None, max_attempts: int = 3) -> IngestionJob:
    job = IngestionJob(
        org_id=org_id, job_type=job_type, created_by=created_by, document_id=document_id,
        document_version_id=document_version_id, chunk_set_id=chunk_set_id, connector_id=connector_id,
        params=params or {}, max_attempts=max_attempts, status="queued", stage="queued", progress=0,
    )
    session.add(job)
    session.flush()
    return job


def add_event(session: Session, job: IngestionJob | None, message: str, *, org_id: uuid.UUID | None = None,
              level: str = "info", stage: str | None = None, document_id: uuid.UUID | None = None,
              data: dict[str, Any] | None = None) -> None:
    session.add(ProcessingEvent(
        org_id=org_id or (job.org_id if job else None),
        job_id=job.id if job else None,
        document_id=document_id or (job.document_id if job else None),
        level=level,
        stage=stage or (job.stage if job else None),
        message=message[:2000],
        data=data or {},
    ))


def set_stage(session: Session, job: IngestionJob, stage: str, progress: int, message: str | None = None) -> None:
    session.refresh(job, ["cancel_requested"])
    if job.cancel_requested:
        raise JobCancelled(f"Job cancelled during {stage}")
    job.stage, job.progress, job.updated_at = stage, max(0, min(100, progress)), utcnow()
    if message:
        add_event(session, job, message, stage=stage)
