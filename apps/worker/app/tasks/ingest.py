"""Document ingestion pipeline:
uploaded -> scanning -> (quarantined | stored) -> extracting -> extracted -> chunking ->
review_required (or approved -> embedding -> indexed when the knowledge base auto-publishes).

Only ids travel through the broker. Document text is never written to logs.
"""
from __future__ import annotations

import json
import tempfile
import uuid
from pathlib import Path

from sqlalchemy import select

from chunking import ChunkingConfig, run_chunking
from parsers.postprocess import require_extracted_text
from parsers.sandbox import SandboxError, run_sandboxed
from security.clamav import ClamdClient, ScannerUnavailable
from security.file_validation import FileRejected, ZipLimits, validate_file
from shared.audit import record_audit
from shared.celery_client import TASK_EMBED, TASK_PROCESS_VERSION, enqueue_after_commit
from shared.chunk_store import create_chunk_set, save_sections
from shared.config import get_settings
from shared.extracted import ExtractedDocument
from shared.jobs import JobCancelled, add_event, create_job, set_stage
from shared.models import (
    ChunkingConfiguration,
    Document,
    DocumentChunk,
    DocumentVersion,
    EmbeddingJob,
    EmbeddingModel,
    IngestionJob,
    KnowledgeBase,
    utcnow,
)
from shared.storage import extracted_key, get_storage, original_key, quarantined_key
from shared.tokenizer import get_token_counter

from ..celery_app import app
from .common import finish_job, log, org_session

RETRYABLE = (ScannerUnavailable, ConnectionError, TimeoutError)


def resolve_chunking_config(s, doc: Document, kb: KnowledgeBase, extraction_meta: dict) -> tuple[ChunkingConfig, uuid.UUID | None]:
    cfg_row = None
    if kb.default_chunking_config_id:
        cfg_row = s.get(ChunkingConfiguration, kb.default_chunking_config_id)
    if cfg_row is None:
        cfg_row = s.scalar(select(ChunkingConfiguration).where(
            ChunkingConfiguration.org_id == doc.org_id, ChunkingConfiguration.is_default.is_(True),
            ChunkingConfiguration.kb_id.is_(None)))
    cfg = ChunkingConfig.from_dict({**(cfg_row.params if cfg_row else {}), "strategy": cfg_row.strategy if cfg_row else "heading_recursive"})
    # Structure-specific defaults when the KB uses the generic default.
    if cfg.strategy == "heading_recursive":
        if extraction_meta.get("record_type") == "tickets":
            cfg.strategy = "ticket"
        elif extraction_meta.get("sheet_names") or (doc.mime_type or "").endswith(("csv", "spreadsheetml.sheet")):
            cfg.strategy = "table"
    return cfg, cfg_row.id if cfg_row else None


@app.task(name=TASK_PROCESS_VERSION, bind=True, max_retries=6, acks_late=True)
def process_document_version(self, org_id: str, job_id: str) -> None:
    with org_session(org_id) as s:
        job = s.get(IngestionJob, uuid.UUID(job_id))
        if job is None:
            # The creating transaction may not be visible yet; retry briefly before giving up.
            if self.request.retries < 5:
                raise self.retry(countdown=2)
            return
        if job.status in ("succeeded", "cancelled"):
            return
        if job.cancel_requested:
            job.status, job.finished_at = "cancelled", utcnow()
            return
        job.status, job.attempts, job.celery_task_id = "running", job.attempts + 1, self.request.id
        job.started_at = job.started_at or utcnow()
        add_event(s, job, f"Processing started (attempt {job.attempts})", stage="start")
        attempts, max_attempts = job.attempts, job.max_attempts
    try:
        _pipeline(org_id, job_id)
    except JobCancelled as exc:
        finish_job(org_id, job_id, "cancelled", error_code="cancelled", error=str(exc), doc_status="failed", doc_detail="Processing cancelled")
    except (FileRejected, SandboxError) as exc:
        code = getattr(exc, "code", "rejected")
        finish_job(org_id, job_id, "failed", error_code=code, error=str(exc), doc_status="failed", doc_detail=str(exc))
    except RETRYABLE as exc:
        if attempts < max_attempts:
            with org_session(org_id) as s:
                job = s.get(IngestionJob, uuid.UUID(job_id))
                job.status = "queued"
                add_event(s, job, f"Transient failure ({type(exc).__name__}); retrying", level="warning")
            raise self.retry(exc=exc, countdown=min(600, 15 * 2**attempts)) from exc
        finish_job(org_id, job_id, "failed", error_code="dependency_unavailable", error=str(exc),
                   doc_status="failed", doc_detail="A required service was unavailable")
    except Exception as exc:  # noqa: BLE001
        log.exception("ingestion failed", job_id=job_id)
        if attempts < max_attempts:
            with org_session(org_id) as s:
                job = s.get(IngestionJob, uuid.UUID(job_id))
                job.status = "queued"
                add_event(s, job, f"Unexpected error ({type(exc).__name__}); retrying", level="warning")
            raise self.retry(exc=exc, countdown=30 * attempts) from exc
        finish_job(org_id, job_id, "failed", error_code="processing_error", error=type(exc).__name__,
                   doc_status="failed", doc_detail="Processing failed")


def _pipeline(org_id: str, job_id: str) -> None:
    settings = get_settings()
    storage = get_storage()
    work = Path(tempfile.mkdtemp(prefix="ingest-", dir="/tmp"))
    try:
        # ------------------------------------------------------------ 1. load + scan
        with org_session(org_id) as s:
            job = s.get(IngestionJob, uuid.UUID(job_id))
            ver = s.get(DocumentVersion, job.document_version_id)
            doc = s.get(Document, job.document_id)
            if doc is None or doc.deleted_at is not None:
                raise JobCancelled("Document was deleted")
            set_stage(s, job, "scanning", 5, "Malware scan started")
            doc.status, doc.progress = "scanning", 5
            ver.status = "scanning"
            src_key = ver.storage_key if ver.storage_key and not ver.quarantine_key else ver.quarantine_key
            filename = ver.original_filename or doc.original_filename or "upload.bin"
            doc_id, ver_id = doc.id, ver.id
        local = work / ("upload" + Path(filename).suffix.lower())
        storage.download_to(src_key, str(local))

        if ver.quarantine_key:  # not yet scanned
            scan = None
            if settings.malware_scan_required:
                with local.open("rb") as fh:
                    scan = ClamdClient(settings.clamav_host, settings.clamav_port, settings.clamav_timeout_s).scan_stream(fh)
            with org_session(org_id) as s:
                job = s.get(IngestionJob, uuid.UUID(job_id))
                ver = s.get(DocumentVersion, ver_id)
                doc = s.get(Document, doc_id)
                ver.scan_result = {"engine": "clamav", "clean": scan.clean if scan else None, "signature": scan.signature if scan else None,
                                   "scanned_at": utcnow().isoformat(), "required": settings.malware_scan_required}
                if scan is not None and not scan.clean:
                    qkey = quarantined_key(org_id, doc_id, ver_id)
                    storage.copy(ver.quarantine_key, qkey)
                    storage.delete(ver.quarantine_key)
                    ver.quarantine_key, ver.status = qkey, "quarantined"
                    doc.status, doc.status_detail, doc.progress = "quarantined", "Malware detected; file quarantined", 100
                    add_event(s, job, "Malware detected; file quarantined", level="error", stage="scanning",
                              data={"signature": scan.signature})
                    record_audit(s, "document.quarantined", org_id=doc.org_id, actor_type="worker", resource_type="document",
                                 resource_id=doc.id, outcome="failure", details={"signature": scan.signature})
                    job.status, job.error_code, job.finished_at = "failed", "malware_detected", utcnow()
                    job.error_message = "Malware detected"
                    return
                # ------------------------------------------------------------ 2. store original
                okey = original_key(org_id, doc_id, ver_id, filename)
                storage.copy(ver.quarantine_key, okey)
                storage.delete(ver.quarantine_key)
                ver.storage_key, ver.quarantine_key, ver.status = okey, None, "stored"
                doc.storage_key = okey
                set_stage(s, job, "stored", 20, "File is clean and stored")

        # ------------------------------------------------------------ 3. extract (sandboxed)
        with org_session(org_id) as s:
            job = s.get(IngestionJob, uuid.UUID(job_id))
            doc = s.get(Document, doc_id)
            set_stage(s, job, "extracting", 25, "Text extraction started")
            doc.status, doc.progress = "extracting", 25
            title_hint = doc.title if doc.metadata_.get("title_from_user") else None
        info = validate_file(local, filename, settings.max_upload_bytes,
                             ZipLimits(max_uncompressed_bytes=settings.max_zip_uncompressed_mb * 1024 * 1024, max_ratio=settings.max_zip_ratio))
        out_json = work / "extracted.json"
        options = {
            "title_hint": title_hint, "encoding": info.encoding, "ocr_enabled": settings.ocr_enabled, "strip_repeated_lines": settings.pdf_strip_repeated_lines,
            "ocr_languages": settings.ocr_languages, "max_pdf_pages": settings.max_pdf_pages,
            "max_ocr_pages": settings.max_ocr_pages, "max_spreadsheet_cells": settings.max_spreadsheet_cells,
        }
        extracted = run_sandboxed(str(local), info.kind, str(out_json), options, settings.parser_memory_mb, settings.parser_timeout_s)
        doc_x = ExtractedDocument.from_dict(extracted)
        require_extracted_text(doc_x)  # never report an empty extraction as a successful document
        counter = get_token_counter()
        token_count = counter.count(doc_x.text)
        artifact_key = extracted_key(org_id, doc_id, ver_id)
        storage.put_bytes(artifact_key, json.dumps(extracted, ensure_ascii=False).encode("utf-8"), "application/json")

        meta = {k: v for k, v in doc_x.metadata.items() if k != "sensitive_spans"}
        with org_session(org_id) as s:
            job = s.get(IngestionJob, uuid.UUID(job_id))
            doc = s.get(Document, doc_id)
            ver = s.get(DocumentVersion, ver_id)
            kb = s.get(KnowledgeBase, doc.kb_id)
            ver.extracted_text = doc_x.text
            ver.extraction_artifact_key = artifact_key
            ver.extraction_metadata = {**meta, "warnings": doc_x.warnings, "title": doc_x.title, "parser": info.kind,
                                       "validation_warnings": info.warnings}
            ver.page_count = meta.get("page_count")
            ver.language = meta.get("language")
            ver.char_count, ver.token_count = len(doc_x.text), token_count
            ver.extracted_at, ver.status = utcnow(), "extracted"
            save_sections(s, ver, [sec.__dict__ for sec in doc_x.sections])
            doc.language = ver.language
            doc.sensitive_flags = meta.get("sensitive", {})
            if doc_x.title and not doc.metadata_.get("title_from_user"):
                doc.title = doc_x.title[:300]
            doc.status, doc.progress = "extracted", 60
            set_stage(s, job, "extracted", 60, f"Extracted {len(doc_x.text)} characters, {token_count} tokens, "
                                               f"{len(doc_x.sections)} sections")
            for w in doc_x.warnings[:20]:
                add_event(s, job, f"Extraction warning: {w}", level="warning", stage="extracting")
            if meta.get("sensitive", {}).get("high_risk"):
                add_event(s, job, "Potentially sensitive content detected: " + ", ".join(meta["sensitive"]["high_risk"]),
                          level="warning", stage="extracting")

            # -------------------------------------------------------- 4. draft chunks
            set_stage(s, job, "chunking", 70, "Generating draft chunks")
            doc.status = "chunking"
            cfg, cfg_id = resolve_chunking_config(s, doc, kb, meta)
            if cfg.strategy == "semantic":
                cfg.strategy = "heading_recursive"  # semantic is interactive-only (Chunking Studio)
            result = run_chunking(doc_x, cfg, counter)
            cs = create_chunk_set(s, doc, ver, result, counter, user_id=None, configuration_id=cfg_id)
            add_event(s, job, f"Draft chunk set created with {result.stats['total_chunks']} chunks ({cfg.strategy})",
                      stage="chunking", data={"chunk_set_id": str(cs.id)})
            doc.latest_version_id = ver.id
            if kb.auto_publish:
                _auto_publish(s, doc, cs.id, job)
            else:
                doc.status, doc.progress, doc.status_detail = "review_required", 100, None
            job.chunk_set_id = cs.id
            job.status, job.progress, job.stage, job.finished_at = "succeeded", 100, "done", utcnow()
            add_event(s, job, "Processing finished", stage="done")
    finally:
        for p in sorted(work.rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()
        work.rmdir()


def _auto_publish(s, doc: Document, chunk_set_id: uuid.UUID, parent_job: IngestionJob) -> None:
    chunks = s.scalars(select(DocumentChunk).where(DocumentChunk.chunk_set_id == chunk_set_id)).all()
    for c in chunks:
        c.review_status, c.approved_at = "approved", utcnow()
    model = s.scalar(select(EmbeddingModel).where(EmbeddingModel.key == get_settings().embed_model_key))
    job = create_job(s, doc.org_id, "embed", document_id=doc.id, document_version_id=parent_job.document_version_id,
                     chunk_set_id=chunk_set_id, params={"publish_on_complete": True, "auto": True})
    s.add(EmbeddingJob(org_id=doc.org_id, job_id=job.id, document_id=doc.id, chunk_set_id=chunk_set_id, model_id=model.id,
                       publish_on_complete=True, total_chunks=sum(1 for c in chunks if c.chunk_role != "parent")))
    doc.status, doc.progress, doc.status_detail = "approved", 80, "Auto-publish: embedding queued"
    add_event(s, parent_job, "Knowledge base auto-publishes: chunks approved automatically, embedding queued", stage="chunking")
    s.flush()
    enqueue_after_commit(s, TASK_EMBED, str(doc.org_id), str(job.id))
