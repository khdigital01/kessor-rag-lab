"""Persistence of chunk sets, chunks and revisions, and the atomic publish operation.

Versioning rules
----------------
* Every content change creates a new chunk_revision with a new checksum computed over the
  exact text that is embedded (context prefix + content).
* An embedding row references one revision and stores its checksum; search requires the
  checksums to match, so changed content can never be served with a stale vector.
* `published_revision_id` is what search sees. Editing a published chunk only changes
  `current_revision_id`; the old revision stays searchable until the new one is approved and
  embedded, then the pointer moves in the same transaction as the vector insert.
* Excluding a chunk clears `published_revision_id` immediately.
* Publishing a chunk set swaps the document's searchable set in one transaction.
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from chunking.engine import ChunkingResult, embedding_text
from chunking.strategies import ChunkDraft

from .identifiers import index_values as identifier_index_values
from .models import (
    ChunkEmbedding,
    ChunkRevision,
    ChunkSet,
    Document,
    DocumentChunk,
    DocumentSection,
    DocumentVersion,
    utcnow,
)
from .text import content_checksum, keyword_aux
from .tokenizer import TokenCounter


class PublishError(ValueError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def embed_input(prefix: str, content: str) -> str:
    return embedding_text(prefix, content)


def save_sections(session: Session, version: DocumentVersion, sections: list[dict[str, Any]]) -> None:
    session.query(DocumentSection).filter(DocumentSection.document_version_id == version.id).delete()
    for i, s in enumerate(sections):
        session.add(DocumentSection(
            org_id=version.org_id, document_id=version.document_id, document_version_id=version.id, ordinal=i,
            level=s.get("level", 0), heading=s.get("heading"), heading_path=s.get("heading_path", []),
            section_type=s.get("section_type", "section"), start_offset=s["start"], end_offset=s["end"],
            page_start=s.get("page_start"), page_end=s.get("page_end"), sheet_name=s.get("sheet"),
        ))


def _new_revision(chunk: DocumentChunk, number: int, content: str, prefix: str, change_type: str,
                  counter: TokenCounter, user_id: uuid.UUID | None, reason: str | None) -> ChunkRevision:
    return ChunkRevision(
        id=uuid.uuid4(), org_id=chunk.org_id, document_id=chunk.document_id, chunk_id=chunk.id, revision_number=number,
        content=content, context_prefix=prefix, heading=chunk.heading,
        content_checksum=content_checksum(embed_input(prefix, content)),
        token_count=counter.count(content), char_count=len(content), change_type=change_type, reason=reason,
        keyword_aux=keyword_aux(content), identifiers=identifier_index_values(content), created_by=user_id,
    )


def create_chunk_set(session: Session, document: Document, version: DocumentVersion, result: ChunkingResult,
                     counter: TokenCounter, user_id: uuid.UUID | None, configuration_id: uuid.UUID | None = None) -> ChunkSet:
    """Create a draft chunk set from a chunking result; previous drafts of the version are discarded."""
    session.execute(
        update(ChunkSet)
        .where(ChunkSet.document_version_id == version.id, ChunkSet.status == "draft")
        .values(status="discarded", updated_at=utcnow())
    )
    cs = ChunkSet(
        id=uuid.uuid4(), org_id=document.org_id, kb_id=document.kb_id, document_id=document.id,
        document_version_id=version.id, configuration_id=configuration_id, config_snapshot=result.config.to_dict(),
        strategy=result.config.strategy, status="draft", stats={**result.stats, "warnings": result.warnings},
        created_by=user_id,
    )
    session.add(cs)
    session.flush()
    ids = [uuid.uuid4() for _ in result.chunks]
    chunks: list[DocumentChunk] = []
    for i, d in enumerate(result.chunks):
        chunks.append(_chunk_from_draft(cs, document, version, d, i, ids, configuration_id))
    session.add_all(chunks)
    session.flush()
    revs = []
    for c, d in zip(chunks, result.chunks):
        rev = _new_revision(c, 1, d.content, d.context_prefix, "generated", counter, user_id, None)
        rev.token_count = d.token_count
        revs.append(rev)
        c.current_revision_id = rev.id
        c.content_checksum = rev.content_checksum
    session.add_all(revs)
    session.flush()
    return cs


def _chunk_from_draft(cs: ChunkSet, document: Document, version: DocumentVersion, d: ChunkDraft, i: int,
                      ids: list[uuid.UUID], configuration_id: uuid.UUID | None) -> DocumentChunk:
    return DocumentChunk(
        id=ids[i], org_id=document.org_id, kb_id=document.kb_id, document_id=document.id, document_version_id=version.id,
        chunk_set_id=cs.id, chunk_index=i, parent_chunk_id=ids[d.parent_index] if d.parent_index is not None else None,
        chunk_role=d.role, heading=d.heading, heading_path=d.heading_path, original_content=d.content,
        context_prefix=d.context_prefix, token_count=d.token_count, char_count=d.char_count, start_offset=d.start,
        end_offset=d.end, source_page=d.page, source_page_end=d.page_end, source_section=d.section,
        strategy=cs.strategy, configuration_id=configuration_id, content_checksum="pending",
        review_status="pending", embedding_status="not_required" if d.role == "parent" else "not_embedded",
        duplicate_of_chunk_id=ids[d.duplicate_of] if d.duplicate_of is not None else None,
        duplicate_kind=d.duplicate_kind, sensitive_flags=d.sensitive,
        metadata_={**d.metadata, "embed_tokens": d.embed_tokens},
    )


def revise_chunk(session: Session, chunk: DocumentChunk, content: str, change_type: str, counter: TokenCounter,
                 user_id: uuid.UUID | None, reason: str | None = None) -> ChunkRevision:
    content = content.strip()
    if not content:
        raise ValueError("Chunk content cannot be empty")
    last = session.scalar(select(func.max(ChunkRevision.revision_number)).where(ChunkRevision.chunk_id == chunk.id)) or 0
    rev = _new_revision(chunk, last + 1, content, chunk.context_prefix, change_type, counter, user_id, reason)
    session.add(rev)
    session.flush()
    chunk.current_revision_id = rev.id
    chunk.reviewed_content = content if content != chunk.original_content else None
    chunk.token_count, chunk.char_count = rev.token_count, rev.char_count
    chunk.content_checksum = rev.content_checksum
    chunk.review_status = "edited"
    chunk.approved_by = chunk.approved_at = None
    if chunk.chunk_role != "parent":
        has_vec = session.scalar(select(func.count()).select_from(ChunkEmbedding).where(ChunkEmbedding.revision_id == rev.id))
        chunk.embedding_status = "embedded" if has_vec else ("stale" if chunk.published_revision_id else "not_embedded")
    chunk.updated_at = utcnow()
    return rev


def reindex_chunks(session: Session, chunk_set_id: uuid.UUID) -> None:
    rows = session.scalars(
        select(DocumentChunk).where(DocumentChunk.chunk_set_id == chunk_set_id).order_by(DocumentChunk.chunk_index, DocumentChunk.created_at)
    ).all()
    # Two passes avoid transient duplicate indexes if a unique index is added later.
    for i, c in enumerate(rows):
        c.chunk_index = i


def publish_chunk_set(session: Session, cs: ChunkSet, model_id: uuid.UUID, user_id: uuid.UUID | None) -> dict[str, Any]:
    """Atomically make `cs` the searchable version of its document."""
    doc = session.scalar(select(Document).where(Document.id == cs.document_id).with_for_update())
    if doc is None or doc.deleted_at is not None:
        raise PublishError("document_unavailable", "Document is deleted or not accessible")
    if cs.status not in ("draft", "published"):
        raise PublishError("invalid_state", f"Chunk set is {cs.status}")
    chunks = session.scalars(select(DocumentChunk).where(DocumentChunk.chunk_set_id == cs.id)).all()
    searchable = [c for c in chunks if c.chunk_role != "parent"]
    pending = [c for c in searchable if c.review_status not in ("approved", "excluded")]
    if pending:
        raise PublishError("review_incomplete", f"{len(pending)} chunks still need approval or exclusion",
                           {"pending_chunk_ids": [str(c.id) for c in pending[:50]]})
    approved = [c for c in searchable if c.review_status == "approved"]
    if not approved:
        raise PublishError("nothing_approved", "At least one chunk must be approved before publishing")
    vec_revs = set(session.scalars(
        select(ChunkEmbedding.revision_id).where(
            ChunkEmbedding.revision_id.in_([c.current_revision_id for c in approved]), ChunkEmbedding.model_id == model_id)
    ).all())
    missing = [c for c in approved if c.current_revision_id not in vec_revs]
    if missing:
        raise PublishError("embeddings_pending", f"{len(missing)} approved chunks have no current embedding",
                           {"chunk_ids": [str(c.id) for c in missing[:50]]})

    now = utcnow()
    previous = session.scalars(
        select(ChunkSet).where(ChunkSet.document_id == cs.document_id, ChunkSet.status == "published", ChunkSet.id != cs.id)
    ).all()
    for p in previous:
        p.status, p.updated_at = "superseded", now
        session.execute(update(DocumentChunk).where(DocumentChunk.chunk_set_id == p.id).values(published_revision_id=None))
    session.flush()
    for c in chunks:
        if c.chunk_role == "parent":
            c.published_revision_id = c.current_revision_id if any(
                x.parent_chunk_id == c.id and x.review_status == "approved" for x in approved) else None
        elif c.review_status == "approved":
            c.published_revision_id = c.current_revision_id
            c.embedding_status = "embedded"
        else:
            c.published_revision_id = None
    cs.status, cs.published_at, cs.published_by, cs.updated_at = "published", now, user_id, now
    doc.active_version_id = cs.document_version_id
    doc.status, doc.progress, doc.status_detail, doc.updated_at = "indexed", 100, None, now
    session.flush()
    return {"published_chunks": len(approved), "excluded_chunks": len(searchable) - len(approved),
            "superseded_sets": [str(p.id) for p in previous]}
