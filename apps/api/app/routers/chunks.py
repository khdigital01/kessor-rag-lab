"""Single-chunk operations: inspect, edit (new revision), split, merge, approve, exclude, restore."""
from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from shared.chunk_store import reindex_chunks, revise_chunk
from shared.models import ChunkEmbedding, ChunkRevision, ChunkSet, Document, DocumentChunk, User, utcnow

from ..common import active_model_id, chunk_out, iso
from ..deps import RequestCtx, require
from ..errors import bad_request, conflict, not_found
from .chunking import _counter, start_embedding

router = APIRouter(prefix="/api/v1/chunks", tags=["chunks"])


class ChunkEdit(BaseModel):
    content: str = Field(min_length=1, max_length=100_000)
    reason: str | None = Field(None, max_length=500)
    remove_previous_immediately: bool = Field(
        False, description="Stop serving the previously published revision now (e.g. content must be removed)")


class SplitRequest(BaseModel):
    position: int = Field(ge=1, description="Character offset in the current content where the second chunk starts")


class MergeRequest(BaseModel):
    chunk_ids: list[uuid.UUID] = Field(min_length=2, max_length=20)


class BulkRequest(BaseModel):
    action: Literal["approve", "exclude", "restore"]
    chunk_ids: list[uuid.UUID] = Field(min_length=1, max_length=2000)


def _load(ctx: RequestCtx, chunk_id: uuid.UUID) -> tuple[DocumentChunk, ChunkSet]:
    c = ctx.db.get(DocumentChunk, chunk_id)  # RLS: only chunks of readable documents
    if c is None:
        raise not_found("Chunk")
    s = ctx.db.get(ChunkSet, c.chunk_set_id)
    doc = ctx.db.get(Document, c.document_id)
    if doc is None or doc.deleted_at is not None:
        raise not_found("Chunk")
    return c, s


def _require_editable(s: ChunkSet, allow_published: bool = True) -> None:
    allowed = ("draft", "published") if allow_published else ("draft",)
    if s.status not in allowed:
        raise conflict("chunk_set_not_editable",
                       f"Chunk set is {s.status}" + ("" if allow_published else "; create a draft from it first"))


@router.get("/{chunk_id}", summary="Chunk details with current and published revisions")
def get_chunk(chunk_id: uuid.UUID, ctx: RequestCtx = Depends(require("document.read"))) -> dict:
    c, s = _load(ctx, chunk_id)
    cur = ctx.db.get(ChunkRevision, c.current_revision_id) if c.current_revision_id else None
    pub = ctx.db.get(ChunkRevision, c.published_revision_id) if c.published_revision_id else None
    parent = ctx.db.get(DocumentChunk, c.parent_chunk_id) if c.parent_chunk_id else None
    emb = ctx.db.execute(select(ChunkEmbedding.revision_id, ChunkEmbedding.model_revision, ChunkEmbedding.created_at)
                         .where(ChunkEmbedding.chunk_id == c.id)).all()
    return chunk_out(c, {
        "chunk_set_status": s.status,
        "current_revision": _rev_out(cur) if cur else None,
        "published_revision": _rev_out(pub) if pub else None,
        "parent": {"id": parent.id, "content": parent.content, "heading_path": parent.heading_path} if parent else None,
        "embeddings": [{"revision_id": r, "model_revision": m, "created_at": iso(t)} for r, m, t in emb],
        "stale_published": bool(pub and cur and pub.id != cur.id),
    })


def _rev_out(r: ChunkRevision, embedded: bool | None = None, author: str | None = None) -> dict:
    return {"id": r.id, "revision_number": r.revision_number, "content": r.content, "context_prefix": r.context_prefix,
            "content_checksum": r.content_checksum, "token_count": r.token_count, "char_count": r.char_count,
            "change_type": r.change_type, "reason": r.reason, "created_by": r.created_by, "created_by_name": author,
            "created_at": iso(r.created_at), "embedded": embedded}


@router.patch("/{chunk_id}", summary="Edit chunk content (creates a new revision)")
def edit(chunk_id: uuid.UUID, body: ChunkEdit, ctx: RequestCtx = Depends(require("chunk.edit"))) -> dict:
    c, s = _load(ctx, chunk_id)
    _require_editable(s)
    if body.content.strip() == c.content.strip():
        raise bad_request("unchanged", "The content is unchanged")
    try:
        rev = revise_chunk(ctx.db, c, body.content, "edit", _counter(), ctx.user_id, body.reason)
    except ValueError as exc:
        raise bad_request("invalid_content", str(exc)) from exc
    if body.remove_previous_immediately:
        c.published_revision_id = None
    ctx.audit("chunk.edit", "chunk", c.id, details={"revision": rev.revision_number, "tokens": rev.token_count,
                                                    "removed_previous": body.remove_previous_immediately})
    ctx.db.commit()
    return get_chunk(chunk_id, ctx)


@router.post("/{chunk_id}/split", summary="Split a draft chunk into two")
def split(chunk_id: uuid.UUID, body: SplitRequest, ctx: RequestCtx = Depends(require("chunk.edit"))) -> dict:
    c, s = _load(ctx, chunk_id)
    _require_editable(s, allow_published=False)
    content = c.content
    if not 0 < body.position < len(content):
        raise bad_request("invalid_position", "Split position must be inside the chunk")
    first, second = content[: body.position].strip(), content[body.position :].strip()
    if not first or not second:
        raise bad_request("empty_part", "Both parts must contain text")
    counter = _counter()
    unedited = c.reviewed_content is None and c.start_offset is not None
    ctx.db.query(DocumentChunk).filter(DocumentChunk.chunk_set_id == s.id, DocumentChunk.chunk_index > c.chunk_index).update(
        {DocumentChunk.chunk_index: DocumentChunk.chunk_index + 1}, synchronize_session=False)
    new = DocumentChunk(org_id=c.org_id, kb_id=c.kb_id, document_id=c.document_id, document_version_id=c.document_version_id,
                        chunk_set_id=s.id, chunk_index=c.chunk_index + 1, parent_chunk_id=c.parent_chunk_id, chunk_role=c.chunk_role,
                        heading=c.heading, heading_path=c.heading_path, original_content=second, context_prefix=c.context_prefix,
                        token_count=counter.count(second), char_count=len(second),
                        start_offset=(c.start_offset + content.index(second, body.position - 1)) if unedited else None,
                        end_offset=c.end_offset if unedited else None, source_page=c.source_page, source_page_end=c.source_page_end,
                        source_section=c.source_section, strategy=c.strategy, configuration_id=c.configuration_id,
                        content_checksum="pending", metadata_={**c.metadata_, "split_from": str(c.id)})
    ctx.db.add(new)
    ctx.db.flush()
    revise_chunk(ctx.db, new, second, "split", counter, ctx.user_id, f"Split from chunk {c.chunk_index}")
    new.reviewed_content = None
    new.review_status = "pending"
    revise_chunk(ctx.db, c, first, "split", counter, ctx.user_id, "Split (first part)")
    if unedited:
        c.end_offset = c.start_offset + len(content[: body.position].rstrip())
    c.review_status = "pending"
    ctx.audit("chunk.split", "chunk", c.id, details={"new_chunk": str(new.id)})
    ctx.db.commit()
    return {"chunks": [chunk_out(c), chunk_out(new)]}


@router.post("/merge", summary="Merge adjacent draft chunks")
def merge(body: MergeRequest, ctx: RequestCtx = Depends(require("chunk.edit"))) -> dict:
    loaded = [_load(ctx, cid) for cid in body.chunk_ids]
    sets = {s.id for _, s in loaded}
    if len(sets) != 1:
        raise bad_request("different_sets", "Chunks must belong to the same chunk set")
    s = loaded[0][1]
    _require_editable(s, allow_published=False)
    chunks = sorted((c for c, _ in loaded), key=lambda c: c.chunk_index)
    idx = [c.chunk_index for c in chunks]
    if idx != list(range(idx[0], idx[0] + len(idx))):
        raise bad_request("not_adjacent", "Only adjacent chunks can be merged")
    if len({c.chunk_role for c in chunks}) != 1:
        raise bad_request("mixed_roles", "Parent and child chunks cannot be merged")
    first = chunks[0]
    text = "\n\n".join(c.content.strip() for c in chunks)
    starts = [c.start_offset for c in chunks if c.start_offset is not None]
    ends = [c.end_offset for c in chunks if c.end_offset is not None]
    revise_chunk(ctx.db, first, text, "merge", _counter(), ctx.user_id, f"Merged {len(chunks)} chunks")
    if len(starts) == len(chunks):
        first.start_offset, first.end_offset = min(starts), max(ends)
    first.source_page_end = max((c.source_page_end or c.source_page or 0) for c in chunks) or first.source_page_end
    first.review_status = "pending"
    for c in chunks[1:]:
        ctx.db.query(DocumentChunk).filter(DocumentChunk.parent_chunk_id == c.id).update(
            {DocumentChunk.parent_chunk_id: first.id}, synchronize_session=False)
        ctx.db.query(DocumentChunk).filter(DocumentChunk.duplicate_of_chunk_id == c.id).update(
            {DocumentChunk.duplicate_of_chunk_id: None}, synchronize_session=False)
        ctx.db.delete(c)
    ctx.db.flush()
    reindex_chunks(ctx.db, s.id)
    ctx.audit("chunk.merge", "chunk", first.id, details={"merged": [str(c.id) for c in chunks[1:]]})
    ctx.db.commit()
    return {"chunk": chunk_out(first)}


def _approve(ctx: RequestCtx, c: DocumentChunk, s: ChunkSet) -> str:
    if c.review_status == "approved":
        return "unchanged"
    c.review_status, c.approved_by, c.approved_at, c.updated_at = "approved", ctx.user_id, utcnow(), utcnow()
    if s.status == "published" and c.chunk_role != "parent":
        has_vec = ctx.db.scalar(select(ChunkEmbedding.id).where(ChunkEmbedding.revision_id == c.current_revision_id,
                                                                ChunkEmbedding.model_id == active_model_id(ctx.db)))
        if has_vec:
            c.published_revision_id, c.embedding_status = c.current_revision_id, "embedded"
            return "activated"
        return "needs_embedding"
    return "approved"


@router.post("/{chunk_id}/approve", summary="Approve a chunk")
def approve(chunk_id: uuid.UUID, ctx: RequestCtx = Depends(require("chunk.approve"))) -> dict:
    c, s = _load(ctx, chunk_id)
    _require_editable(s)
    outcome = _approve(ctx, c, s)
    ctx.audit("chunk.approve", "chunk", c.id, details={"outcome": outcome})
    ctx.db.commit()
    job = None
    if outcome == "needs_embedding" and ctx.principal.has("embedding.generate"):
        job = start_embedding(ctx, s, publish_on_complete=False, chunk_ids=[str(c.id)])
    return {"chunk": chunk_out(c), "outcome": outcome, "embedding_job": job}


@router.post("/{chunk_id}/exclude", summary="Exclude a chunk (removed from search immediately)")
def exclude(chunk_id: uuid.UUID, ctx: RequestCtx = Depends(require("chunk.edit"))) -> dict:
    c, s = _load(ctx, chunk_id)
    _require_editable(s)
    c.review_status, c.published_revision_id, c.updated_at = "excluded", None, utcnow()
    ctx.audit("chunk.exclude", "chunk", c.id)
    ctx.db.commit()
    return {"chunk": chunk_out(c)}


@router.post("/{chunk_id}/restore", summary="Restore an excluded chunk (needs approval again)")
def restore(chunk_id: uuid.UUID, ctx: RequestCtx = Depends(require("chunk.edit"))) -> dict:
    c, s = _load(ctx, chunk_id)
    _require_editable(s)
    if c.review_status != "excluded":
        raise conflict("not_excluded", "Only excluded chunks can be restored")
    c.review_status, c.updated_at = "pending", utcnow()
    ctx.audit("chunk.restore", "chunk", c.id)
    ctx.db.commit()
    return {"chunk": chunk_out(c)}


@router.post("/bulk", summary="Approve, exclude or restore many chunks")
def bulk(body: BulkRequest, ctx: RequestCtx = Depends(require("chunk.edit"))) -> dict:
    if body.action == "approve" and not ctx.principal.has("chunk.approve"):
        from ..errors import forbidden

        raise forbidden("Approving chunks requires chunk.approve")
    done = 0
    needs_embedding: dict[uuid.UUID, list[str]] = {}
    for cid in body.chunk_ids:
        c, s = _load(ctx, cid)
        _require_editable(s)
        if body.action == "approve":
            if _approve(ctx, c, s) == "needs_embedding":
                needs_embedding.setdefault(s.id, []).append(str(c.id))
        elif body.action == "exclude":
            c.review_status, c.published_revision_id = "excluded", None
        elif c.review_status == "excluded":
            c.review_status = "pending"
        done += 1
    ctx.audit(f"chunk.bulk_{body.action}", "chunk_set", None, details={"count": done})
    ctx.db.commit()
    jobs = []
    if ctx.principal.has("embedding.generate"):
        for set_id, ids in needs_embedding.items():
            jobs.append(start_embedding(ctx, ctx.db.get(ChunkSet, set_id), False, ids))
    return {"updated": done, "embedding_jobs": jobs}


@router.get("/{chunk_id}/revisions", summary="Revision history of a chunk")
def revisions(chunk_id: uuid.UUID, ctx: RequestCtx = Depends(require("document.read"))) -> list[dict]:
    c, _ = _load(ctx, chunk_id)
    revs = ctx.db.execute(select(ChunkRevision, User.display_name).outerjoin(User, User.id == ChunkRevision.created_by)
                          .where(ChunkRevision.chunk_id == c.id).order_by(ChunkRevision.revision_number.desc())).all()
    embedded = set(ctx.db.scalars(select(ChunkEmbedding.revision_id).where(ChunkEmbedding.chunk_id == c.id)).all())
    return [{**_rev_out(r, r.id in embedded, name), "is_current": r.id == c.current_revision_id,
             "is_published": r.id == c.published_revision_id} for r, name in revs]


@router.post("/{chunk_id}/embed", status_code=202, summary="Embed this chunk's approved current revision")
def embed_chunk(chunk_id: uuid.UUID, ctx: RequestCtx = Depends(require("embedding.generate"))) -> dict:
    c, s = _load(ctx, chunk_id)
    _require_editable(s)
    if c.review_status != "approved":
        raise conflict("not_approved", "Only approved chunks are embedded")
    return start_embedding(ctx, s, publish_on_complete=False, chunk_ids=[str(c.id)])
