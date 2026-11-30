"""Embedding jobs: approved chunk revisions -> local BGE-M3 vectors -> pgvector.

* Idempotent: a (revision, model) pair is embedded once (unique constraint + pre-check).
* Re-use: identical text (same checksum and model) in the organization reuses the vector.
* Model version tracking: the service's reported revision must match the registered model.
* Atomic activation: for chunks of a published set, `published_revision_id` moves to the new
  revision in the same transaction that inserts its vector.
"""
from __future__ import annotations

import time
import uuid

from sqlalchemy import select

from shared.celery_client import TASK_EMBED
from shared.chunk_store import PublishError, embed_input, publish_chunk_set
from shared.config import get_settings
from shared.embeddings_client import EmbeddingServiceError, get_embedding_client
from shared.jobs import JobCancelled, add_event, set_stage
from shared.models import (
    ChunkEmbedding,
    ChunkRevision,
    ChunkSet,
    Document,
    DocumentChunk,
    EmbeddingJob,
    EmbeddingModel,
    IngestionJob,
    utcnow,
)

from ..celery_app import app
from .common import finish_job, log, org_session


@app.task(name=TASK_EMBED, bind=True, max_retries=5, acks_late=True)
def embed_chunks(self, org_id: str, job_id: str) -> None:
    with org_session(org_id) as s:
        job = s.get(IngestionJob, uuid.UUID(job_id))
        if job is None:
            if self.request.retries < 5:
                raise self.retry(countdown=2)
            return
        if job.status in ("succeeded", "cancelled"):
            return
        job.status, job.attempts, job.celery_task_id = "running", job.attempts + 1, self.request.id
        job.started_at = job.started_at or utcnow()
        attempts, max_attempts = job.attempts, job.max_attempts
    try:
        _run(org_id, job_id)
    except JobCancelled as exc:
        _finish_embedding_job(org_id, job_id, "cancelled", str(exc))
        finish_job(org_id, job_id, "cancelled", error_code="cancelled", error=str(exc))
    except EmbeddingServiceError as exc:
        transient = exc.status in (None, 503, 504)
        if transient and attempts < max_attempts:
            with org_session(org_id) as s:
                job = s.get(IngestionJob, uuid.UUID(job_id))
                job.status = "queued"
                add_event(s, job, "Embedding service unavailable; retrying", level="warning", stage="embedding")
            raise self.retry(exc=exc, countdown=min(600, 20 * 2**attempts)) from exc
        _finish_embedding_job(org_id, job_id, "failed", str(exc))
        finish_job(org_id, job_id, "failed", error_code=exc.code or "embedding_failed", error=str(exc))
    except Exception as exc:  # noqa: BLE001
        log.exception("embedding job failed", job_id=job_id)
        _finish_embedding_job(org_id, job_id, "failed", type(exc).__name__)
        finish_job(org_id, job_id, "failed", error_code="embedding_failed", error=type(exc).__name__)


def _finish_embedding_job(org_id: str, job_id: str, status: str, error: str | None = None) -> None:
    with org_session(org_id) as s:
        ej = s.scalar(select(EmbeddingJob).where(EmbeddingJob.job_id == uuid.UUID(job_id)))
        if ej:
            ej.status, ej.finished_at, ej.error_message = status, utcnow(), error


def _run(org_id: str, job_id: str) -> None:
    settings = get_settings()
    client = get_embedding_client()
    started = time.perf_counter()
    with org_session(org_id) as s:
        job = s.get(IngestionJob, uuid.UUID(job_id))
        ej = s.scalar(select(EmbeddingJob).where(EmbeddingJob.job_id == job.id))
        model = s.get(EmbeddingModel, ej.model_id)
        cs = s.get(ChunkSet, job.chunk_set_id)
        doc = s.get(Document, cs.document_id)
        if doc is None or doc.deleted_at is not None:
            raise JobCancelled("Document was deleted")
        set_stage(s, job, "embedding", 5, f"Embedding with {model.key}@{model.revision[:12]}")
        ej.status, ej.started_at = "running", ej.started_at or utcnow()
        if doc.status != "indexed":
            doc.status, doc.status_detail = "embedding", None
        q = select(DocumentChunk).where(
            DocumentChunk.chunk_set_id == cs.id, DocumentChunk.review_status == "approved", DocumentChunk.chunk_role != "parent")
        only = job.params.get("chunk_ids")
        if only:
            q = q.where(DocumentChunk.id.in_([uuid.UUID(x) for x in only]))
        chunks = s.scalars(q.order_by(DocumentChunk.chunk_index)).all()
        targets = [(c.id, c.current_revision_id) for c in chunks]
        existing = set(s.scalars(select(ChunkEmbedding.revision_id).where(
            ChunkEmbedding.revision_id.in_([r for _, r in targets]), ChunkEmbedding.model_id == model.id)).all())
        todo = [(cid, rid) for cid, rid in targets if rid not in existing]
        ej.total_chunks = len(targets)
        publish_on_complete = bool(ej.publish_on_complete)
        model_id, model_rev, cs_id, published_set = model.id, model.revision, cs.id, cs.status == "published"
        add_event(s, job, f"{len(targets)} approved chunks, {len(existing)} already embedded, {len(todo)} to embed",
                  stage="embedding")
        # Chunks already embedded for their current revision may still need activation.
        if published_set:
            for c in chunks:
                if c.current_revision_id in existing:
                    c.published_revision_id, c.embedding_status = c.current_revision_id, "embedded"

    service = client.models()
    if service.get("revision") != model_rev or int(service.get("dimension") or 0) != 1024:
        raise EmbeddingServiceError("Embedding service model revision does not match the registered model", 409, "model_mismatch")

    done = reused = 0
    batch = max(1, settings.embed_batch_size)
    for i in range(0, len(todo), batch):
        part = todo[i : i + batch]
        with org_session(org_id) as s:
            job = s.get(IngestionJob, uuid.UUID(job_id))
            revs = {r.id: r for r in s.scalars(select(ChunkRevision).where(ChunkRevision.id.in_([rid for _, rid in part]))).all()}
            # Re-use vectors of identical text (same checksum + model) within the organization.
            reuse_rows = s.execute(select(ChunkEmbedding.content_checksum, ChunkEmbedding.embedding).where(
                ChunkEmbedding.model_id == model_id,
                ChunkEmbedding.content_checksum.in_([r.content_checksum for r in revs.values()]))).all()
            reuse = {cs_: vec for cs_, vec in reuse_rows}
            need = [(cid, rid) for cid, rid in part if revs[rid].content_checksum not in reuse]
        vectors: dict[uuid.UUID, list[float]] = {}
        if need:
            texts = [embed_input(revs[rid].context_prefix, revs[rid].content) for _, rid in need]
            result = client.embed(texts)
            if result.revision != model_rev or result.dimension != 1024:
                raise EmbeddingServiceError("Embedding revision changed during the job", 409, "model_mismatch")
            for (_, rid), vec in zip(need, result.vectors):
                vectors[rid] = vec
        with org_session(org_id) as s:
            job = s.get(IngestionJob, uuid.UUID(job_id))
            for cid, rid in part:
                rev = revs[rid]
                vec = vectors.get(rid)
                if vec is None:
                    vec = list(reuse[rev.content_checksum])
                    reused += 1
                if s.scalar(select(ChunkEmbedding.id).where(ChunkEmbedding.revision_id == rid, ChunkEmbedding.model_id == model_id)):
                    continue
                s.add(ChunkEmbedding(org_id=rev.org_id, document_id=rev.document_id, chunk_id=cid, revision_id=rid,
                                     model_id=model_id, model_revision=model_rev, dimension=1024, normalization="l2",
                                     content_checksum=rev.content_checksum, embedding=vec))
                chunk = s.get(DocumentChunk, cid)
                if chunk.current_revision_id == rid:
                    chunk.embedding_status = "embedded"
                    if published_set and chunk.review_status == "approved":
                        chunk.published_revision_id = rid  # atomic activation of the new revision
                done += 1
            ej = s.scalar(select(EmbeddingJob).where(EmbeddingJob.job_id == job.id))
            ej.embedded_chunks, ej.reused_chunks = done, reused
            set_stage(s, job, "embedding", 5 + int(90 * min(len(todo), i + batch) / max(1, len(todo))),
                      f"Embedded {min(len(todo), i + batch)}/{len(todo)} chunks")

    with org_session(org_id) as s:
        job = s.get(IngestionJob, uuid.UUID(job_id))
        ej = s.scalar(select(EmbeddingJob).where(EmbeddingJob.job_id == job.id))
        cs = s.get(ChunkSet, cs_id)
        doc = s.get(Document, cs.document_id)
        ej.duration_ms = int((time.perf_counter() - started) * 1000)
        ej.status, ej.finished_at = "succeeded", utcnow()
        result: dict = {"embedded": done, "reused": reused, "already_embedded": len(targets) - len(todo)}
        if publish_on_complete and cs.status == "draft":
            try:
                result["publish"] = publish_chunk_set(s, cs, model_id, job.created_by)
                add_event(s, job, "Chunk set published; document is searchable", stage="publish")
            except PublishError as exc:
                result["publish_error"] = {"code": exc.code, "message": str(exc)}
                add_event(s, job, f"Publish skipped: {exc}", level="warning", stage="publish")
                doc.status = "approved" if exc.code == "review_incomplete" else doc.status
        elif cs.status == "published":
            doc.status, doc.status_detail = "indexed", None
        else:
            doc.status, doc.status_detail = "approved", "Embedded; ready to publish"
        job.result = {**(job.result or {}), **result}
        job.status, job.progress, job.stage, job.finished_at = "succeeded", 100, "done", utcnow()
        add_event(s, job, f"Embedding finished in {ej.duration_ms} ms", stage="done", data=result)
