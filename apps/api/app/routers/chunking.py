"""Chunking: strategies, saved configurations, previews (no writes), draft chunk sets, publish."""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from chunking import STRATEGY_INFO, ChunkingConfig, ChunkingConfigError, run_chunking
from shared.celery_client import TASK_EMBED, enqueue
from shared.chunk_store import PublishError, create_chunk_set, publish_chunk_set, revise_chunk
from shared.embeddings_client import EmbeddingServiceError, get_embedding_client
from shared.extracted import ExtractedDocument
from shared.jobs import create_job
from shared.models import (
    ChunkingConfiguration,
    ChunkRevision,
    ChunkSet,
    Document,
    DocumentChunk,
    DocumentVersion,
    EmbeddingJob,
    utcnow,
)
from shared.tokenizer import TokenizerUnavailable, get_token_counter

from ..common import active_model_id, chunk_out, get_document, get_kb, idempotent, iso, job_out
from ..deps import RequestCtx, require
from ..errors import ApiError, conflict, not_found
from .documents import load_artifact, resolve_version

router = APIRouter(tags=["chunking"])


class ConfigIn(BaseModel):
    strategy: str = "heading_recursive"
    chunk_size: int = Field(500, ge=1, le=8064)
    chunk_overlap: int = Field(80, ge=0)
    min_chunk_size: int = Field(40, ge=0)
    preserve_headings: bool = True
    preserve_paragraphs: bool = True
    preserve_table_headers: bool = True
    include_document_title: bool = True
    include_section_title: bool = True
    remove_empty: bool = True
    detect_duplicates: bool = True
    near_duplicate_threshold: float = Field(0.9, ge=0.5, le=1.0)
    parent_chunk_size: int = Field(1500, ge=1, le=8064)
    child_chunk_size: int = Field(250, ge=1, le=8064)
    rows_per_chunk: int | None = Field(None, ge=1, le=10000)
    semantic_breakpoint_percentile: float = Field(90.0, ge=50, le=99)

    @model_validator(mode="after")
    def _validate(self) -> ConfigIn:
        try:
            ChunkingConfig.from_dict(self.model_dump()).validate()
        except ChunkingConfigError as exc:
            raise ValueError("; ".join(exc.errors)) from exc
        return self


class PreviewRequest(BaseModel):
    version_id: uuid.UUID | None = None
    config: ConfigIn | None = None
    configuration_id: uuid.UUID | None = None
    configs: list[ConfigIn] | None = Field(None, max_length=4, description="Compare up to 4 configurations")
    include_chunks: bool = True
    max_chunks: int = Field(1000, ge=1, le=5000)


class ChunkRequest(BaseModel):
    version_id: uuid.UUID | None = None
    config: ConfigIn | None = None
    configuration_id: uuid.UUID | None = None


class ConfigurationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(None, max_length=1000)
    kb_id: uuid.UUID | None = None
    config: ConfigIn
    is_default: bool = False


class PublishRequest(BaseModel):
    embed_if_needed: bool = True


def _doc_for_version(ver: DocumentVersion) -> ExtractedDocument:
    if not ver.extraction_artifact_key:
        raise conflict("not_extracted", "The document has not been extracted yet")
    return ExtractedDocument.from_dict(load_artifact(ver.extraction_artifact_key))


def _resolve_config(ctx: RequestCtx, config: ConfigIn | None, configuration_id: uuid.UUID | None) -> tuple[ChunkingConfig, uuid.UUID | None]:
    if configuration_id:
        row = ctx.db.get(ChunkingConfiguration, configuration_id)
        if row is None:
            raise not_found("Chunking configuration")
        return ChunkingConfig.from_dict({**row.params, "strategy": row.strategy}), row.id
    return ChunkingConfig.from_dict((config or ConfigIn()).model_dump()), None


def _counter():  # noqa: ANN202
    try:
        return get_token_counter()
    except TokenizerUnavailable as exc:
        raise ApiError(503, "tokenizer_unavailable", str(exc)) from exc


def _embed_fn(cfg: ChunkingConfig):  # noqa: ANN202
    if cfg.strategy != "semantic":
        return None
    client = get_embedding_client()

    def embed(texts: list[str]) -> list[list[float]]:
        try:
            return client.embed(texts).vectors
        except EmbeddingServiceError as exc:
            raise ApiError(503, "embedding_unavailable", f"Semantic chunking needs the embedding service: {exc}") from exc

    return embed


def _run(doc_x: ExtractedDocument, cfg: ChunkingConfig) -> Any:
    try:
        return run_chunking(doc_x, cfg, _counter(), embed=_embed_fn(cfg))
    except ChunkingConfigError as exc:
        raise ApiError(422, "invalid_chunking_config", "; ".join(exc.errors), exc.errors) from exc
    except RuntimeError as exc:
        raise ApiError(422, "chunking_failed", str(exc)) from exc


def _draft_out(i: int, c: Any) -> dict[str, Any]:
    return {"index": i, "content": c.content, "heading_path": c.heading_path, "heading": c.heading, "role": c.role,
            "parent_index": c.parent_index, "start_offset": c.start, "end_offset": c.end, "source_page": c.page,
            "source_page_end": c.page_end, "section": c.section, "token_count": c.token_count, "char_count": c.char_count,
            "embed_tokens": c.embed_tokens, "context_prefix": c.context_prefix, "duplicate_of": c.duplicate_of,
            "duplicate_kind": c.duplicate_kind, "sensitive": c.sensitive, "metadata": c.metadata}


# ------------------------------------------------------------------ strategies + configurations
@router.get("/api/v1/chunking/strategies", summary="Available chunking strategies and defaults")
def strategies(ctx: RequestCtx = Depends(require("chunk.preview"))) -> dict:
    return {"strategies": [{"key": k, **v} for k, v in STRATEGY_INFO.items()], "default_config": ChunkingConfig().to_dict(),
            "tokenizer": "BAAI/bge-m3 (XLM-RoBERTa SentencePiece)", "model_max_tokens": 8192}


@router.get("/api/v1/chunking/configurations", summary="Saved chunking configurations")
def list_configs(kb_id: uuid.UUID | None = None, ctx: RequestCtx = Depends(require("chunk.preview"))) -> list[dict]:
    stmt = select(ChunkingConfiguration)
    if kb_id:
        stmt = stmt.where((ChunkingConfiguration.kb_id == kb_id) | ChunkingConfiguration.kb_id.is_(None))
    return [_cfg_out(c) for c in ctx.db.scalars(stmt.order_by(ChunkingConfiguration.is_default.desc(), ChunkingConfiguration.name)).all()]


def _cfg_out(c: ChunkingConfiguration) -> dict:
    return {"id": c.id, "name": c.name, "description": c.description, "kb_id": c.kb_id, "strategy": c.strategy,
            "params": c.params, "is_default": c.is_default, "created_at": iso(c.created_at)}


@router.post("/api/v1/chunking/configurations", status_code=201, summary="Save a chunking configuration")
def create_config(body: ConfigurationCreate, ctx: RequestCtx = Depends(require("chunk.edit"))) -> dict:
    if body.kb_id:
        get_kb(ctx, body.kb_id, "write")
    if body.is_default and not ctx.principal.has("knowledge.update"):
        raise ApiError(403, "forbidden", "Setting the default configuration requires knowledge.update")
    params = body.config.model_dump()
    strategy = params.pop("strategy")
    if body.is_default:
        for c in ctx.db.scalars(select(ChunkingConfiguration).where(ChunkingConfiguration.is_default.is_(True),
                                                                     ChunkingConfiguration.kb_id.is_(body.kb_id) if body.kb_id is None
                                                                     else ChunkingConfiguration.kb_id == body.kb_id)):
            c.is_default = False
    row = ChunkingConfiguration(org_id=ctx.org_id, kb_id=body.kb_id, name=body.name, description=body.description,
                                strategy=strategy, params=params, is_default=body.is_default, created_by=ctx.user_id)
    ctx.db.add(row)
    ctx.db.flush()
    ctx.audit("chunking_config.create", "chunking_configuration", row.id, details={"strategy": strategy})
    ctx.db.commit()
    return _cfg_out(row)


# ------------------------------------------------------------------ preview (no writes)
@router.post("/api/v1/documents/{doc_id}/chunk-preview", summary="Preview chunks for one or more configurations")
def preview(doc_id: uuid.UUID, body: PreviewRequest, ctx: RequestCtx = Depends(require("chunk.preview"))) -> dict:
    doc = get_document(ctx, doc_id)
    ver = resolve_version(ctx, doc, body.version_id)
    doc_x = _doc_for_version(ver)
    if body.configs:
        configs = [(ChunkingConfig.from_dict(c.model_dump()), None) for c in body.configs]
    else:
        configs = [_resolve_config(ctx, body.config, body.configuration_id)]
    previews = []
    for cfg, cfg_id in configs:
        result = _run(doc_x, cfg)
        item: dict[str, Any] = {"config": cfg.to_dict(), "configuration_id": cfg_id, "stats": result.stats,
                                "warnings": result.warnings}
        if body.include_chunks:
            item["chunks"] = [_draft_out(i, c) for i, c in enumerate(result.chunks[: body.max_chunks])]
            item["truncated"] = len(result.chunks) > body.max_chunks
        previews.append(item)
    return {"document_id": doc.id, "version_id": ver.id, "original_chars": len(doc_x.text), "previews": previews,
            "note": "Preview only. Nothing was saved and the searchable version is unchanged."}


# ------------------------------------------------------------------ draft chunk sets
@router.post("/api/v1/documents/{doc_id}/chunk", status_code=201, summary="Regenerate draft chunks (replaces the current draft)")
def regenerate(doc_id: uuid.UUID, body: ChunkRequest, ctx: RequestCtx = Depends(require("chunk.preview", "chunk.edit"))) -> dict:
    doc = get_document(ctx, doc_id)
    ver = resolve_version(ctx, doc, body.version_id)
    cfg, cfg_id = _resolve_config(ctx, body.config, body.configuration_id)

    def run() -> dict:
        result = _run(_doc_for_version(ver), cfg)
        cs = create_chunk_set(ctx.db, doc, ver, result, _counter(), ctx.user_id, cfg_id)
        if doc.status in ("extracted", "failed", "approved") and doc.active_version_id is None:
            doc.status = "review_required"
        ctx.audit("chunk_set.create", "chunk_set", cs.id, details={"strategy": cfg.strategy, "chunks": result.stats["total_chunks"]})
        ctx.db.commit()
        return chunk_set_detail(cs.id, ctx)

    return idempotent(ctx, f"chunk:{doc_id}", body.model_dump(), run)


@router.get("/api/v1/documents/{doc_id}/chunk-sets", summary="Chunk sets of a document")
def chunk_sets(doc_id: uuid.UUID, include_discarded: bool = False, ctx: RequestCtx = Depends(require("document.read"))) -> list[dict]:
    doc = get_document(ctx, doc_id, include_deleted=True)
    stmt = select(ChunkSet).where(ChunkSet.document_id == doc.id)
    if not include_discarded:
        stmt = stmt.where(ChunkSet.status != "discarded")
    sets = ctx.db.scalars(stmt.order_by(ChunkSet.created_at.desc()).limit(50)).all()
    return [_set_out(ctx, s) for s in sets]


def _set_counts(ctx: RequestCtx, set_id: uuid.UUID) -> dict[str, Any]:
    rows = ctx.db.execute(select(DocumentChunk.review_status, DocumentChunk.embedding_status, DocumentChunk.chunk_role,
                                 (DocumentChunk.published_revision_id.is_not(None)).label("pub"), func.count())
                          .where(DocumentChunk.chunk_set_id == set_id)
                          .group_by(DocumentChunk.review_status, DocumentChunk.embedding_status, DocumentChunk.chunk_role,
                                    DocumentChunk.published_revision_id.is_not(None))).all()
    out = {"total": 0, "approved": 0, "pending": 0, "edited": 0, "excluded": 0, "embedded": 0, "searchable": 0, "parents": 0}
    for review, emb, role, pub, n in rows:
        if role == "parent":
            out["parents"] += n
            continue
        out["total"] += n
        out[review] = out.get(review, 0) + n
        if emb == "embedded":
            out["embedded"] += n
        if pub:
            out["searchable"] += n
    approved = out["approved"]
    out["embedding_coverage_pct"] = round(100 * out["embedded"] / approved, 1) if approved else 0.0
    return out


def _set_out(ctx: RequestCtx, s: ChunkSet) -> dict:
    cfg = ctx.db.get(ChunkingConfiguration, s.configuration_id) if s.configuration_id else None
    return {"id": s.id, "document_id": s.document_id, "document_version_id": s.document_version_id, "status": s.status,
            "strategy": s.strategy, "config": s.config_snapshot, "configuration_id": s.configuration_id,
            "configuration_name": cfg.name if cfg else None, "stats": s.stats, "counts": _set_counts(ctx, s.id),
            "source_chunk_set_id": s.source_chunk_set_id, "created_at": iso(s.created_at), "published_at": iso(s.published_at)}


@router.get("/api/v1/chunk-sets/{set_id}", summary="Chunk set details with live review and embedding counts")
def chunk_set_detail(set_id: uuid.UUID, ctx: RequestCtx = Depends(require("document.read"))) -> dict:
    s = ctx.db.get(ChunkSet, set_id)
    if s is None:
        raise not_found("Chunk set")
    return _set_out(ctx, s)


@router.get("/api/v1/documents/{doc_id}/chunks", summary="Chunks of a chunk set (default: current draft, else published)")
def list_chunks(doc_id: uuid.UUID, chunk_set_id: uuid.UUID | None = None, review_status: str | None = Query(None, max_length=16),
                ctx: RequestCtx = Depends(require("document.read"))) -> dict:
    doc = get_document(ctx, doc_id)  # deleted documents expose no chunk content
    if chunk_set_id is None:
        s = (ctx.db.scalar(select(ChunkSet).where(ChunkSet.document_id == doc.id, ChunkSet.status == "draft")
                           .order_by(ChunkSet.created_at.desc()).limit(1))
             or ctx.db.scalar(select(ChunkSet).where(ChunkSet.document_id == doc.id, ChunkSet.status == "published")))
        if s is None:
            return {"chunk_set": None, "chunks": []}
    else:
        s = ctx.db.get(ChunkSet, chunk_set_id)
        if s is None or s.document_id != doc.id:
            raise not_found("Chunk set")
    stmt = select(DocumentChunk).where(DocumentChunk.chunk_set_id == s.id)
    if review_status:
        stmt = stmt.where(DocumentChunk.review_status == review_status)
    chunks = ctx.db.scalars(stmt.order_by(DocumentChunk.chunk_index).limit(5000)).all()
    rev_counts = dict(ctx.db.execute(select(ChunkRevision.chunk_id, func.count()).where(
        ChunkRevision.chunk_id.in_([c.id for c in chunks])).group_by(ChunkRevision.chunk_id)).all()) if chunks else {}
    return {"chunk_set": _set_out(ctx, s), "chunks": [chunk_out(c, {"revision_count": rev_counts.get(c.id, 1)}) for c in chunks]}


@router.post("/api/v1/chunk-sets/{set_id}/approve-all", summary="Approve every pending or edited chunk in the set")
def approve_all(set_id: uuid.UUID, include_duplicates: bool = True, ctx: RequestCtx = Depends(require("chunk.approve"))) -> dict:
    s = _editable_set(ctx, set_id, allow_published=True)
    now, n = utcnow(), 0
    for c in ctx.db.scalars(select(DocumentChunk).where(DocumentChunk.chunk_set_id == s.id,
                                                        DocumentChunk.review_status.in_(("pending", "edited")))):
        if not include_duplicates and c.duplicate_of_chunk_id:
            continue
        c.review_status, c.approved_by, c.approved_at = "approved", ctx.user_id, now
        n += 1
    ctx.audit("chunk_set.approve_all", "chunk_set", s.id, details={"approved": n})
    ctx.db.commit()
    return {"approved": n, "chunk_set": _set_out(ctx, s)}


def _editable_set(ctx: RequestCtx, set_id: uuid.UUID, allow_published: bool = False) -> ChunkSet:
    s = ctx.db.get(ChunkSet, set_id)
    if s is None:
        raise not_found("Chunk set")
    if s.status not in (("draft", "published") if allow_published else ("draft",)):
        raise conflict("chunk_set_not_editable", f"Chunk set is {s.status}")
    doc = ctx.db.get(Document, s.document_id)
    if doc is None or doc.deleted_at is not None:
        raise not_found("Document")
    return s


def start_embedding(ctx: RequestCtx, s: ChunkSet, publish_on_complete: bool, chunk_ids: list[str] | None = None) -> dict:
    model_id = active_model_id(ctx.db)
    busy = ctx.db.scalar(select(EmbeddingJob.job_id).where(EmbeddingJob.chunk_set_id == s.id,
                                                           EmbeddingJob.status.in_(("queued", "running"))).limit(1))
    if busy and not chunk_ids:
        raise conflict("embedding_in_progress", "An embedding job is already running for this chunk set", {"job_id": str(busy)})
    total = ctx.db.scalar(select(func.count()).select_from(DocumentChunk).where(
        DocumentChunk.chunk_set_id == s.id, DocumentChunk.review_status == "approved", DocumentChunk.chunk_role != "parent"))
    if not total:
        raise conflict("nothing_approved", "Approve chunks before generating embeddings")
    job = create_job(ctx.db, ctx.org_id, "embed", created_by=ctx.user_id, document_id=s.document_id,
                     document_version_id=s.document_version_id, chunk_set_id=s.id,
                     params={"publish_on_complete": publish_on_complete, **({"chunk_ids": chunk_ids} if chunk_ids else {})})
    ctx.db.add(EmbeddingJob(org_id=ctx.org_id, job_id=job.id, document_id=s.document_id, chunk_set_id=s.id, model_id=model_id,
                            total_chunks=total if not chunk_ids else len(chunk_ids), publish_on_complete=publish_on_complete,
                            created_by=ctx.user_id))
    ctx.db.query(DocumentChunk).filter(DocumentChunk.chunk_set_id == s.id, DocumentChunk.review_status == "approved",
                                       DocumentChunk.embedding_status.in_(("not_embedded", "stale", "failed"))).update(
        {DocumentChunk.embedding_status: "queued"}, synchronize_session=False)
    ctx.audit("embedding.start", "chunk_set", s.id, details={"approved_chunks": total, "publish_on_complete": publish_on_complete})
    ctx.db.commit()
    enqueue(TASK_EMBED, str(ctx.org_id), str(job.id))
    return job_out(job)


@router.post("/api/v1/chunk-sets/{set_id}/publish", summary="Publish the chunk set as the searchable version")
def publish(set_id: uuid.UUID, body: PublishRequest | None = None, ctx: RequestCtx = Depends(require("chunk.approve"))) -> dict:
    body = body or PublishRequest()
    s = _editable_set(ctx, set_id)
    try:
        result = publish_chunk_set(ctx.db, s, active_model_id(ctx.db), ctx.user_id)
    except PublishError as exc:
        if exc.code == "embeddings_pending" and body.embed_if_needed:
            ctx.db.rollback()
            s = _editable_set(ctx, set_id)
            if not ctx.principal.has("embedding.generate"):
                raise ApiError(403, "forbidden", "Generating embeddings requires embedding.generate") from exc
            job = start_embedding(ctx, s, publish_on_complete=True)
            return {"status": "embedding", "message": "Embeddings are being generated; the set publishes when they finish.",
                    "job": job}
        raise ApiError(409, exc.code, str(exc), exc.details) from exc
    ctx.audit("chunk_set.publish", "chunk_set", s.id, details=result)
    ctx.db.commit()
    return {"status": "published", **result, "chunk_set": _set_out(ctx, s)}


@router.post("/api/v1/chunk-sets/{set_id}/clone", status_code=201, summary="Create an editable draft from a chunk set")
def clone(set_id: uuid.UUID, ctx: RequestCtx = Depends(require("chunk.edit"))) -> dict:
    src = ctx.db.get(ChunkSet, set_id)
    if src is None:
        raise not_found("Chunk set")
    get_document(ctx, src.document_id)  # access check (RLS + deleted documents)
    ctx.db.query(ChunkSet).filter(ChunkSet.document_version_id == src.document_version_id, ChunkSet.status == "draft").update(
        {ChunkSet.status: "discarded"}, synchronize_session=False)
    new = ChunkSet(org_id=src.org_id, kb_id=src.kb_id, document_id=src.document_id, document_version_id=src.document_version_id,
                   configuration_id=src.configuration_id, config_snapshot=src.config_snapshot, strategy=src.strategy,
                   status="draft", stats=src.stats, source_chunk_set_id=src.id, created_by=ctx.user_id)
    ctx.db.add(new)
    ctx.db.flush()
    counter = _counter()
    id_map: dict[uuid.UUID, uuid.UUID] = {}
    olds = ctx.db.scalars(select(DocumentChunk).where(DocumentChunk.chunk_set_id == src.id).order_by(DocumentChunk.chunk_index)).all()
    for o in olds:
        id_map[o.id] = uuid.uuid4()
    for o in olds:
        c = DocumentChunk(id=id_map[o.id], org_id=o.org_id, kb_id=o.kb_id, document_id=o.document_id,
                          document_version_id=o.document_version_id, chunk_set_id=new.id, chunk_index=o.chunk_index,
                          parent_chunk_id=id_map.get(o.parent_chunk_id) if o.parent_chunk_id else None, chunk_role=o.chunk_role,
                          heading=o.heading, heading_path=o.heading_path, original_content=o.original_content,
                          reviewed_content=o.reviewed_content, context_prefix=o.context_prefix, token_count=o.token_count,
                          char_count=o.char_count, start_offset=o.start_offset, end_offset=o.end_offset, source_page=o.source_page,
                          source_page_end=o.source_page_end, source_section=o.source_section, strategy=o.strategy,
                          configuration_id=o.configuration_id, content_checksum="pending",
                          review_status=o.review_status if o.review_status in ("approved", "excluded") else "pending",
                          embedding_status="not_required" if o.chunk_role == "parent" else "not_embedded",
                          duplicate_of_chunk_id=id_map.get(o.duplicate_of_chunk_id) if o.duplicate_of_chunk_id else None,
                          duplicate_kind=o.duplicate_kind, sensitive_flags=o.sensitive_flags, metadata_=o.metadata_,
                          approved_by=o.approved_by, approved_at=o.approved_at)
        ctx.db.add(c)
    ctx.db.flush()
    for o in olds:
        c = ctx.db.get(DocumentChunk, id_map[o.id])
        status = c.review_status
        revise_chunk(ctx.db, c, o.content, "clone", counter, ctx.user_id, f"Cloned from chunk set {src.id}")
        c.review_status = status  # cloning keeps review decisions; vectors are reused by checksum
        if c.reviewed_content is None and o.reviewed_content:
            c.reviewed_content = o.reviewed_content
    ctx.audit("chunk_set.clone", "chunk_set", new.id, details={"source": str(src.id)})
    ctx.db.commit()
    return _set_out(ctx, new)


@router.post("/api/v1/documents/{doc_id}/embed", status_code=202, summary="Generate local embeddings for approved chunks")
def embed_document(doc_id: uuid.UUID, chunk_set_id: uuid.UUID | None = None, publish_on_complete: bool = False,
                   ctx: RequestCtx = Depends(require("embedding.generate"))) -> dict:
    doc = get_document(ctx, doc_id)
    s = ctx.db.get(ChunkSet, chunk_set_id) if chunk_set_id else (
        ctx.db.scalar(select(ChunkSet).where(ChunkSet.document_id == doc.id, ChunkSet.status == "draft")
                      .order_by(ChunkSet.created_at.desc()).limit(1))
        or ctx.db.scalar(select(ChunkSet).where(ChunkSet.document_id == doc.id, ChunkSet.status == "published")))
    if s is None or s.document_id != doc.id:
        raise not_found("Chunk set")
    if s.status not in ("draft", "published"):
        raise conflict("chunk_set_not_editable", f"Chunk set is {s.status}")
    return idempotent(ctx, f"embed:{s.id}", {"publish": publish_on_complete}, lambda: start_embedding(ctx, s, publish_on_complete))
