"""Shared API helpers: pagination, idempotency keys, access checks and serializers."""
from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any, Generic, TypeVar

from fastapi import Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from shared.models import Document, KnowledgeBase

from .deps import RequestCtx
from .errors import ApiError, forbidden, not_found
from .redis_client import get_redis

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class Pagination:
    def __init__(self, limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
        self.limit, self.offset = limit, offset


def page(items: list[Any], total: int, p: Pagination) -> dict[str, Any]:
    return {"items": items, "total": total, "limit": p.limit, "offset": p.offset}


# ------------------------------------------------------------------ idempotency
def idempotent(ctx: RequestCtx, scope: str, payload: Any, fn: Callable[[], Any]) -> Any:
    """Run `fn` once per (user, scope, Idempotency-Key). Replays return the stored response."""
    key = ctx.request.headers.get("idempotency-key")
    if not key:
        return fn()
    if len(key) > 128:
        raise ApiError(400, "invalid_idempotency_key", "Idempotency-Key must be at most 128 characters")
    digest = hashlib.sha256(json.dumps(jsonable_encoder(payload), sort_keys=True, default=str).encode()).hexdigest()
    rkey = f"idem:{ctx.user_id}:{scope}:{hashlib.sha256(key.encode()).hexdigest()}"
    r = get_redis()
    if not r.set(rkey, json.dumps({"state": "pending", "hash": digest}), nx=True, ex=86400):
        stored = json.loads(r.get(rkey) or "{}")
        if stored.get("hash") != digest:
            raise ApiError(422, "idempotency_key_reused", "Idempotency-Key was used with a different request")
        if stored.get("state") == "pending":
            raise ApiError(409, "request_in_progress", "A request with this Idempotency-Key is still in progress")
        ctx.request.state.idempotent_replay = True
        return stored["response"]
    try:
        result = fn()
    except Exception:
        r.delete(rkey)
        raise
    r.set(rkey, json.dumps({"state": "done", "hash": digest, "response": jsonable_encoder(result)}), ex=86400)
    return result


# ------------------------------------------------------------------ access checks
ACCESS = {"read": 1, "write": 2, "manage": 3}


def kb_access(db: Session, kb: KnowledgeBase) -> int:
    return int(db.execute(text("SELECT app_kb_access_level(:id, :vis)"), {"id": kb.id, "vis": kb.visibility}).scalar() or 0)


def get_kb(ctx: RequestCtx, kb_id: uuid.UUID, need: str = "read") -> KnowledgeBase:
    kb = ctx.db.get(KnowledgeBase, kb_id)  # RLS hides knowledge bases the user cannot read
    if kb is None or kb.deleted_at is not None:
        raise not_found("Knowledge base")
    if need != "read":
        level = kb_access(ctx.db, kb)
        # Organization-visible knowledge bases accept writes from any role holding the RBAC permission.
        if level < ACCESS[need] and not (kb.visibility == "organization" and need == "write"):
            raise forbidden(f"You need {need} access to this knowledge base")
    return kb


def get_document(ctx: RequestCtx, doc_id: uuid.UUID, include_deleted: bool = False) -> Document:
    doc = ctx.db.get(Document, doc_id)  # RLS: classification, KB access and document ACLs
    if doc is None or (doc.deleted_at is not None and not include_deleted):
        raise not_found("Document")
    return doc


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def kb_out(kb: KnowledgeBase, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": kb.id, "name": kb.name, "slug": kb.slug, "description": kb.description,
        "default_classification": kb.default_classification, "visibility": kb.visibility,
        "auto_publish": kb.auto_publish, "default_chunking_config_id": kb.default_chunking_config_id,
        "language": kb.language, "created_at": iso(kb.created_at), "updated_at": iso(kb.updated_at), **(extra or {}),
    }


def document_out(d: Document, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": d.id, "kb_id": d.kb_id, "title": d.title, "source_type": d.source_type,
        "original_filename": d.original_filename, "mime_type": d.mime_type, "file_size": d.file_size,
        "source_uri": d.source_uri, "sha256": d.sha256, "language": d.language, "classification": d.classification,
        "status": d.status, "status_detail": d.status_detail, "progress": d.progress,
        "active_version_id": d.active_version_id, "latest_version_id": d.latest_version_id,
        "sensitive_flags": d.sensitive_flags, "created_by": d.created_by, "created_at": iso(d.created_at),
        "updated_at": iso(d.updated_at), "deleted_at": iso(d.deleted_at), **(extra or {}),
    }


def job_out(j: Any) -> dict[str, Any]:
    return {
        "id": j.id, "job_type": j.job_type, "status": j.status, "stage": j.stage, "progress": j.progress,
        "document_id": j.document_id, "document_version_id": j.document_version_id, "chunk_set_id": j.chunk_set_id,
        "connector_id": j.connector_id, "attempts": j.attempts, "max_attempts": j.max_attempts,
        "cancel_requested": j.cancel_requested, "error_code": j.error_code, "error_message": j.error_message,
        "params": j.params, "result": j.result, "created_by": j.created_by, "created_at": iso(j.created_at),
        "started_at": iso(j.started_at), "finished_at": iso(j.finished_at), "updated_at": iso(j.updated_at),
    }


def chunk_out(c: Any, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": c.id, "chunk_set_id": c.chunk_set_id, "document_id": c.document_id, "document_version_id": c.document_version_id,
        "chunk_index": c.chunk_index, "parent_chunk_id": c.parent_chunk_id, "chunk_role": c.chunk_role,
        "heading": c.heading, "heading_path": c.heading_path, "content": c.content, "original_content": c.original_content,
        "reviewed_content": c.reviewed_content, "context_prefix": c.context_prefix, "token_count": c.token_count,
        "char_count": c.char_count, "start_offset": c.start_offset, "end_offset": c.end_offset, "source_page": c.source_page,
        "source_page_end": c.source_page_end, "source_section": c.source_section, "strategy": c.strategy,
        "configuration_id": c.configuration_id, "content_checksum": c.content_checksum, "review_status": c.review_status,
        "embedding_status": c.embedding_status, "current_revision_id": c.current_revision_id,
        "published_revision_id": c.published_revision_id, "searchable": c.published_revision_id is not None,
        "duplicate_of_chunk_id": c.duplicate_of_chunk_id, "duplicate_kind": c.duplicate_kind,
        "sensitive_flags": c.sensitive_flags, "metadata": c.metadata_, "approved_by": c.approved_by,
        "approved_at": iso(c.approved_at), "updated_at": iso(c.updated_at), **(extra or {}),
    }


def active_model_id(db: Session) -> uuid.UUID:
    from shared.config import get_settings
    from shared.models import EmbeddingModel

    mid = db.scalar(select(EmbeddingModel.id).where(EmbeddingModel.key == get_settings().embed_model_key))
    if mid is None:
        raise ApiError(503, "model_not_registered", "The embedding model is not registered; run `make init`.")
    return mid
