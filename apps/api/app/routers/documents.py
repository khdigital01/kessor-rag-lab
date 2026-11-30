"""Documents: upload, manual articles, versions, extracted text, original download, ACLs, delete."""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select

from security.file_validation import FileRejected, ZipLimits, validate_file
from shared.celery_client import TASK_PROCESS_VERSION, TASK_PURGE_DOCUMENT, enqueue
from shared.config import get_settings
from shared.constants import CLASSIFICATION_LEVEL
from shared.jobs import create_job
from shared.models import (
    ChunkEmbedding,
    ChunkSet,
    Document,
    DocumentAcl,
    DocumentChunk,
    DocumentSection,
    DocumentVersion,
    IngestionJob,
    ProcessingEvent,
    Role,
    User,
    utcnow,
)
from shared.storage import get_storage, quarantine_key

from ..common import Pagination, document_out, get_document, get_kb, idempotent, iso, job_out, page
from ..deps import RequestCtx, rate_limit, require, require_any
from ..errors import ApiError, bad_request, conflict, forbidden, not_found

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
Classification = Literal["public", "internal", "confidential", "restricted"]


class ArticleCreate(BaseModel):
    kb_id: uuid.UUID
    title: str = Field(min_length=2, max_length=300)
    body: str = Field(min_length=10, max_length=500_000, description="Markdown body")
    classification: Classification | None = None
    source_type: Literal["manual", "ticket_import"] = "manual"


class DocumentUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=300)
    classification: Classification | None = None


class AclEntry(BaseModel):
    principal_type: Literal["user", "role"]
    user_id: uuid.UUID | None = None
    role_key: str | None = None
    access: Literal["read", "write"] = "read"


def _check_classification(ctx: RequestCtx, classification: str) -> None:
    if CLASSIFICATION_LEVEL[classification] > ctx.principal.clearance_level:
        raise bad_request("classification_above_clearance",
                          f"You cannot create '{classification}' documents with '{ctx.principal.clearance}' clearance")


def _ingest(ctx: RequestCtx, *, kb_id: uuid.UUID, path: Path, filename: str, title: str | None, classification: str | None,
            source_type: str, existing: Document | None = None, allow_duplicate: bool = False) -> dict:
    settings = get_settings()
    kb = get_kb(ctx, kb_id, "write")
    try:
        info = validate_file(path, filename, settings.max_upload_bytes,
                             ZipLimits(max_uncompressed_bytes=settings.max_zip_uncompressed_mb * 1024 * 1024,
                                       max_ratio=settings.max_zip_ratio))
    except FileRejected as exc:
        ctx.audit("document.upload", "knowledge_base", kb.id, outcome="failure", details={"reason": exc.code})
        ctx.db.commit()
        raise ApiError(415 if exc.code in ("unsupported_type", "signature_mismatch") else 400, exc.code, str(exc)) from exc
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    classification = classification or (existing.classification if existing else kb.default_classification)
    _check_classification(ctx, classification)

    if existing is None and not allow_duplicate:
        dup = ctx.db.scalar(select(Document).where(Document.kb_id == kb.id, Document.sha256 == sha, Document.deleted_at.is_(None)))
        if dup is not None:
            raise conflict("duplicate_document", "This file already exists in the knowledge base", {"document_id": str(dup.id)})
    if existing is not None and existing.sha256 == sha:
        raise conflict("unchanged_version", "The uploaded file is identical to the current version")

    if existing is None:
        doc = Document(org_id=ctx.org_id, kb_id=kb.id, title=(title or Path(filename).stem.replace("_", " "))[:300],
                       source_type=source_type, original_filename=filename[:255], mime_type=info.mime,
                       file_size=path.stat().st_size, sha256=sha, classification=classification, status="uploaded",
                       created_by=ctx.user_id, metadata_={"title_from_user": bool(title), "validation_warnings": info.warnings})
        ctx.db.add(doc)
        ctx.db.flush()
        number = 1
        if classification == "restricted":  # restricted documents need an explicit ACL; include the uploader
            ctx.db.add(DocumentAcl(org_id=ctx.org_id, document_id=doc.id, principal_type="user", user_id=ctx.user_id,
                                   access="write", created_by=ctx.user_id))
    else:
        doc = existing
        number = (ctx.db.scalar(select(func.max(DocumentVersion.version_number)).where(DocumentVersion.document_id == doc.id)) or 0) + 1
        doc.sha256, doc.file_size, doc.mime_type, doc.original_filename = sha, path.stat().st_size, info.mime, filename[:255]
        doc.status, doc.progress, doc.status_detail, doc.updated_at = "uploaded", 0, None, utcnow()
    ver = DocumentVersion(org_id=ctx.org_id, document_id=doc.id, version_number=number, sha256=sha,
                          file_size=path.stat().st_size, mime_type=info.mime, original_filename=filename[:255],
                          created_by=ctx.user_id, status="uploaded")
    ctx.db.add(ver)
    ctx.db.flush()
    ver.quarantine_key = quarantine_key(ctx.org_id, doc.id, ver.id)
    with path.open("rb") as fh:
        get_storage().put_file(ver.quarantine_key, fh, "application/octet-stream", {"sha256": sha})
    doc.latest_version_id = ver.id
    job = create_job(ctx.db, ctx.org_id, "ingest", created_by=ctx.user_id, document_id=doc.id, document_version_id=ver.id,
                     params={"source_type": source_type, "version_number": number})
    ctx.audit("document.upload", "document", doc.id, details={"version": number, "size": ver.file_size, "type": info.kind,
                                                              "classification": classification})
    ctx.db.commit()
    job.celery_task_id = enqueue(TASK_PROCESS_VERSION, str(ctx.org_id), str(job.id))
    ctx.db.commit()
    return {"document": document_out(doc), "version": {"id": ver.id, "version_number": number}, "job": job_out(job)}


def _spool(upload: UploadFile) -> Path:
    limit = get_settings().max_upload_bytes
    tmp = Path(tempfile.mkdtemp(prefix="upload-")) / "file"
    size = 0
    with tmp.open("wb") as out:
        while chunk := upload.file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                shutil.rmtree(tmp.parent, ignore_errors=True)
                raise ApiError(413, "file_too_large", f"File exceeds the {get_settings().max_upload_mb} MB limit")
            out.write(chunk)
    return tmp


@router.post("/upload", status_code=202, summary="Upload a document (validated, malware-scanned, then processed)")
def upload(
    file: UploadFile = File(...),
    kb_id: uuid.UUID = Form(...),
    title: str | None = Form(None, max_length=300),
    classification: Classification | None = Form(None),
    allow_duplicate: bool = Form(False),
    source_type: Literal["upload", "ticket_import"] = Form("upload"),
    ctx: RequestCtx = Depends(require("document.upload")),
) -> dict:
    rate_limit(ctx.principal, "upload", get_settings().rate_limit_upload_per_min)
    if not file.filename:
        raise bad_request("missing_filename", "The upload has no file name")
    path = _spool(file)
    try:
        payload = {"kb": str(kb_id), "name": file.filename, "sha": hashlib.sha256(path.read_bytes()).hexdigest(),
                   "title": title, "classification": classification, "source_type": source_type}
        return idempotent(ctx, "document.upload", payload, lambda: _ingest(
            ctx, kb_id=kb_id, path=path, filename=file.filename, title=title, classification=classification,
            source_type=source_type, allow_duplicate=allow_duplicate))
    finally:
        shutil.rmtree(path.parent, ignore_errors=True)


@router.post("/articles", status_code=202, summary="Create a manual knowledge article (Markdown)")
def create_article(body: ArticleCreate, ctx: RequestCtx = Depends(require("document.upload"))) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="article-")) / "article.md"
    try:
        tmp.write_text(f"# {body.title}\n\n{body.body}\n", encoding="utf-8")
        name = (body.title[:80].replace("/", "-") or "article") + ".md"
        return idempotent(ctx, "document.article", body.model_dump(), lambda: _ingest(
            ctx, kb_id=body.kb_id, path=tmp, filename=name, title=body.title, classification=body.classification,
            source_type=body.source_type))
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)


@router.post("/{doc_id}/versions", status_code=202, summary="Upload a new version of a document")
def new_version(doc_id: uuid.UUID, file: UploadFile = File(...), ctx: RequestCtx = Depends(require("document.upload"))) -> dict:
    doc = get_document(ctx, doc_id)
    path = _spool(file)
    try:
        return _ingest(ctx, kb_id=doc.kb_id, path=path, filename=file.filename or doc.original_filename or "upload",
                       title=None, classification=None, source_type=doc.source_type, existing=doc)
    finally:
        shutil.rmtree(path.parent, ignore_errors=True)


@router.get("", summary="List documents")
def list_documents(
    kb_id: uuid.UUID | None = None,
    status: str | None = Query(None, max_length=32),
    classification: Classification | None = None,
    source_type: str | None = Query(None, max_length=32),
    q: str | None = Query(None, max_length=200),
    include_deleted: bool = False,
    sort: Literal["updated_desc", "created_desc", "title"] = "updated_desc",
    p: Pagination = Depends(),
    ctx: RequestCtx = Depends(require("document.read")),
) -> dict:
    stmt = select(Document)
    if not include_deleted:
        stmt = stmt.where(Document.deleted_at.is_(None))
    if kb_id:
        stmt = stmt.where(Document.kb_id == kb_id)
    if status:
        stmt = stmt.where(Document.status == status)
    if classification:
        stmt = stmt.where(Document.classification == classification)
    if source_type:
        stmt = stmt.where(Document.source_type == source_type)
    if q:
        stmt = stmt.where(or_(Document.title.ilike(f"%{q}%"), Document.original_filename.ilike(f"%{q}%")))
    total = ctx.db.scalar(select(func.count()).select_from(stmt.subquery()))
    order = {"updated_desc": Document.updated_at.desc(), "created_desc": Document.created_at.desc(), "title": Document.title}[sort]
    docs = ctx.db.scalars(stmt.order_by(order).limit(p.limit).offset(p.offset)).all()
    ids = [d.id for d in docs]
    chunk_counts = dict(ctx.db.execute(
        select(DocumentChunk.document_id, func.count()).where(DocumentChunk.document_id.in_(ids),
                                                                DocumentChunk.published_revision_id.is_not(None))
        .group_by(DocumentChunk.document_id)).all()) if ids else {}
    return page([document_out(d, {"searchable_chunks": chunk_counts.get(d.id, 0)}) for d in docs], total, p)


@router.get("/{doc_id}", summary="Document details (deleted documents: 404 unless include_deleted by auditors/managers)")
def get_doc(doc_id: uuid.UUID, include_deleted: bool = False, ctx: RequestCtx = Depends(require("document.read"))) -> dict:
    if include_deleted and not (ctx.principal.has("audit.read") or ctx.principal.has("knowledge.delete")):
        include_deleted = False
    doc = get_document(ctx, doc_id, include_deleted=include_deleted)
    versions = ctx.db.scalars(select(DocumentVersion).where(DocumentVersion.document_id == doc.id)
                              .order_by(DocumentVersion.version_number.desc())).all()
    sets = ctx.db.scalars(select(ChunkSet).where(ChunkSet.document_id == doc.id, ChunkSet.status != "discarded")
                          .order_by(ChunkSet.created_at.desc()).limit(20)).all()
    jobs = ctx.db.scalars(select(IngestionJob).where(IngestionJob.document_id == doc.id)
                          .order_by(IngestionJob.created_at.desc()).limit(10)).all()
    acl = ctx.db.execute(select(DocumentAcl, User.email, Role.key).outerjoin(User, User.id == DocumentAcl.user_id)
                         .outerjoin(Role, Role.id == DocumentAcl.role_id).where(DocumentAcl.document_id == doc.id)).all()
    kb = get_kb(ctx, doc.kb_id) if doc.deleted_at is None else None
    return document_out(doc, {
        "kb_name": kb.name if kb else None,
        "metadata": {k: v for k, v in doc.metadata_.items() if k != "title_from_user"},
        "versions": [_version_out(v) for v in versions],
        "chunk_sets": [{"id": s.id, "status": s.status, "strategy": s.strategy, "document_version_id": s.document_version_id,
                        "stats": s.stats, "created_at": iso(s.created_at), "published_at": iso(s.published_at)} for s in sets],
        "jobs": [job_out(j) for j in jobs],
        "acl": [{"id": a.id, "principal_type": a.principal_type, "user_id": a.user_id, "user_email": email, "role_key": rk,
                 "access": a.access} for a, email, rk in acl],
    })


def _version_out(v: DocumentVersion) -> dict:
    return {"id": v.id, "version_number": v.version_number, "status": v.status, "sha256": v.sha256, "file_size": v.file_size,
            "mime_type": v.mime_type, "original_filename": v.original_filename, "page_count": v.page_count,
            "language": v.language, "char_count": v.char_count, "token_count": v.token_count, "scan_result": v.scan_result,
            "extraction_metadata": {k: v.extraction_metadata.get(k) for k in ("warnings", "title", "parser", "sensitive",
                                                                              "ocr_pages", "scanned_pages", "sheet_names",
                                                                              "formula_cells", "block_counts", "khmer_ratio")},
            "created_at": iso(v.created_at), "extracted_at": iso(v.extracted_at)}


@router.get("/{doc_id}/versions", summary="Document versions")
def versions(doc_id: uuid.UUID, ctx: RequestCtx = Depends(require("document.read"))) -> list[dict]:
    doc = get_document(ctx, doc_id, include_deleted=True)
    rows = ctx.db.scalars(select(DocumentVersion).where(DocumentVersion.document_id == doc.id)
                          .order_by(DocumentVersion.version_number.desc())).all()
    return [_version_out(v) for v in rows]


@lru_cache(maxsize=64)
def load_artifact(key: str) -> dict:
    return json.loads(get_storage().get_bytes(key))


def resolve_version(ctx: RequestCtx, doc: Document, version_id: uuid.UUID | None) -> DocumentVersion:
    vid = version_id or doc.latest_version_id or doc.active_version_id
    ver = ctx.db.get(DocumentVersion, vid) if vid else None
    if ver is None or ver.document_id != doc.id:
        raise not_found("Document version")
    return ver


@router.get("/{doc_id}/extracted-text", summary="Extracted text with pages, sections and blocks")
def extracted_text(doc_id: uuid.UUID, version_id: uuid.UUID | None = None, ctx: RequestCtx = Depends(require("document.read"))) -> dict:
    doc = get_document(ctx, doc_id)
    ver = resolve_version(ctx, doc, version_id)
    if ver.extracted_text is None:
        raise conflict("not_extracted", f"Version {ver.version_number} has not been extracted yet (status: {ver.status})")
    sections = ctx.db.scalars(select(DocumentSection).where(DocumentSection.document_version_id == ver.id)
                              .order_by(DocumentSection.ordinal)).all()
    art = load_artifact(ver.extraction_artifact_key) if ver.extraction_artifact_key else {}
    return {
        "document_id": doc.id, "version_id": ver.id, "version_number": ver.version_number, "title": doc.title,
        "text": ver.extracted_text, "char_count": ver.char_count, "token_count": ver.token_count,
        "language": ver.language, "page_count": ver.page_count,
        "pages": art.get("pages", []),
        "blocks": [{"type": b["type"], "start": b["start"], "end": b["end"], "page": b.get("page"), "level": b.get("level"),
                    "heading_path": b.get("heading_path", []), "sheet": b.get("sheet")} for b in art.get("blocks", [])],
        "sections": [{"heading": s.heading, "level": s.level, "heading_path": s.heading_path, "start": s.start_offset,
                      "end": s.end_offset, "page_start": s.page_start, "page_end": s.page_end, "sheet": s.sheet_name,
                      "section_type": s.section_type} for s in sections],
        "warnings": ver.extraction_metadata.get("warnings", []),
        "sensitive_spans": (art.get("metadata") or {}).get("sensitive_spans", [])[:500],
        "metadata": {k: ver.extraction_metadata.get(k) for k in ("parser", "sensitive", "ocr_pages", "scanned_pages",
                                                                  "sheet_names", "khmer_ratio", "block_counts")},
    }


@router.get("/{doc_id}/original", summary="Download or view the original file")
def original(doc_id: uuid.UUID, version_id: uuid.UUID | None = None, ctx: RequestCtx = Depends(require("document.read"))):
    doc = get_document(ctx, doc_id)
    ver = resolve_version(ctx, doc, version_id)
    if not ver.storage_key:
        raise conflict("not_available", "The original is not available (not yet scanned, quarantined or purged)")
    body = get_storage().stream(ver.storage_key)
    inline = (ver.mime_type == "application/pdf")
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in (ver.original_filename or "document"))[:120]
    ctx.audit("document.download", "document", doc.id, details={"version": ver.version_number, "inline": inline})
    ctx.db.commit()
    headers = {
        "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{safe}"',
        "Content-Security-Policy": "sandbox; default-src 'none'; object-src 'self'",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
        "X-Frame-Options": "SAMEORIGIN",
    }
    return StreamingResponse(body.iter_chunks(64 * 1024), media_type=ver.mime_type if inline else "application/octet-stream",
                             headers=headers)


@router.post("/{doc_id}/extract", status_code=202, summary="Re-run extraction for the latest version")
def re_extract(doc_id: uuid.UUID, ctx: RequestCtx = Depends(require("document.upload"))) -> dict:
    doc = get_document(ctx, doc_id)
    ver = resolve_version(ctx, doc, None)
    if ver.status == "quarantined":
        raise conflict("quarantined", "Quarantined files cannot be processed")
    busy = ctx.db.scalar(select(IngestionJob.id).where(IngestionJob.document_id == doc.id,
                                                       IngestionJob.status.in_(("queued", "running"))).limit(1))
    if busy:
        raise conflict("job_in_progress", "A processing job is already running for this document", {"job_id": str(busy)})
    job = create_job(ctx.db, ctx.org_id, "ingest", created_by=ctx.user_id, document_id=doc.id, document_version_id=ver.id,
                     params={"reextract": True})
    doc.status, doc.progress = "uploaded", 0
    ctx.audit("document.reextract", "document", doc.id)
    ctx.db.commit()
    enqueue(TASK_PROCESS_VERSION, str(ctx.org_id), str(job.id))
    return job_out(job)


@router.get("/{doc_id}/events", summary="Processing log (no document content)")
def events(doc_id: uuid.UUID, limit: int = Query(200, le=1000), ctx: RequestCtx = Depends(require("document.read"))) -> list[dict]:
    doc = get_document(ctx, doc_id, include_deleted=True)
    rows = ctx.db.scalars(select(ProcessingEvent).where(ProcessingEvent.document_id == doc.id)
                          .order_by(ProcessingEvent.created_at.desc()).limit(limit)).all()
    return [{"id": e.id, "job_id": e.job_id, "level": e.level, "stage": e.stage, "message": e.message, "data": e.data,
             "created_at": iso(e.created_at)} for e in rows]


@router.patch("/{doc_id}", summary="Update title or classification")
def update_doc(doc_id: uuid.UUID, body: DocumentUpdate, ctx: RequestCtx = Depends(require("knowledge.update"))) -> dict:
    doc = get_document(ctx, doc_id)
    get_kb(ctx, doc.kb_id, "write")
    data = body.model_dump(exclude_unset=True)
    if "classification" in data:
        _check_classification(ctx, data["classification"])
    for k, v in data.items():
        setattr(doc, k, v)
    if "title" in data:
        doc.metadata_ = {**doc.metadata_, "title_from_user": True}
    doc.updated_at = utcnow()
    ctx.audit("document.update", "document", doc.id, details={"fields": sorted(data)})
    ctx.db.commit()
    return document_out(doc)


@router.put("/{doc_id}/acl", summary="Replace the document access-control list")
def set_acl(doc_id: uuid.UUID, entries: list[AclEntry], ctx: RequestCtx = Depends(require("knowledge.update"))) -> dict:
    doc = get_document(ctx, doc_id)
    get_kb(ctx, doc.kb_id, "manage")
    if doc.classification == "restricted" and not entries:
        raise bad_request("acl_required", "Restricted documents need at least one ACL entry")
    ctx.db.execute(delete(DocumentAcl).where(DocumentAcl.document_id == doc.id))
    role_keys = {e.role_key for e in entries if e.principal_type == "role"}
    covered = any(e.principal_type == "user" and e.user_id == ctx.user_id for e in entries) or bool(role_keys & set(ctx.principal.role_keys))
    if not covered:  # never lock yourself out of a document you are managing
        entries = [*entries, AclEntry(principal_type="user", user_id=ctx.user_id, access="write")]
    for e in entries:
        role_id = None
        if e.principal_type == "role":
            role_id = ctx.db.scalar(select(Role.id).where(Role.key == e.role_key))
            if role_id is None:
                raise bad_request("unknown_role", f"Unknown role '{e.role_key}'")
        elif not e.user_id:
            raise bad_request("invalid_acl", "user_id is required for user entries")
        ctx.db.add(DocumentAcl(org_id=ctx.org_id, document_id=doc.id, principal_type=e.principal_type,
                               user_id=e.user_id if e.principal_type == "user" else None, role_id=role_id, access=e.access,
                               created_by=ctx.user_id))
    ctx.audit("document.acl_changed", "document", doc.id, details={"entries": len(entries)})
    ctx.db.commit()
    return get_doc(doc_id, ctx=ctx)


@router.delete("/{doc_id}", status_code=200, summary="Delete a document (removed from search immediately)")
def delete_doc(doc_id: uuid.UUID, ctx: RequestCtx = Depends(require_any("knowledge.delete", "document.upload"))) -> dict:
    doc = get_document(ctx, doc_id)
    if not ctx.principal.has("knowledge.delete") and doc.created_by != ctx.user_id:
        raise forbidden("Only the uploader or a knowledge manager can delete this document")
    get_kb(ctx, doc.kb_id, "write")
    now = utcnow()
    removed = ctx.db.execute(delete(ChunkEmbedding).where(ChunkEmbedding.document_id == doc.id)).rowcount
    set_ids = ctx.db.scalars(select(ChunkSet.id).where(ChunkSet.document_id == doc.id)).all()
    if set_ids:
        ctx.db.query(DocumentChunk).filter(DocumentChunk.chunk_set_id.in_(set_ids)).update(
            {DocumentChunk.published_revision_id: None}, synchronize_session=False)
        ctx.db.query(ChunkSet).filter(ChunkSet.id.in_(set_ids), ChunkSet.status.in_(("draft", "published"))).update(
            {ChunkSet.status: "superseded"}, synchronize_session=False)
    for j in ctx.db.scalars(select(IngestionJob).where(IngestionJob.document_id == doc.id, IngestionJob.status.in_(("queued", "running")))):
        j.cancel_requested = True
    doc.deleted_at, doc.status, doc.active_version_id, doc.updated_at = now, "archived", None, now
    ctx.audit("document.delete", "document", doc.id, details={"vectors_removed": removed})
    ctx.db.commit()
    days = get_settings().document_purge_after_days
    if days == 0:
        enqueue(TASK_PURGE_DOCUMENT, str(ctx.org_id), str(doc.id))
    return {"id": doc.id, "status": "archived", "vectors_removed": removed,
            "purge": "now" if days == 0 else f"after {days} days"}
