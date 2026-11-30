"""Knowledge bases: CRUD and access grants."""
from __future__ import annotations

import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, text

from shared.constants import CLASSIFICATION_LEVEL
from shared.models import (
    ChunkEmbedding,
    ChunkingConfiguration,
    ChunkSet,
    Document,
    DocumentChunk,
    KnowledgeBase,
    KnowledgeBasePermission,
    Role,
    User,
    utcnow,
)

from ..common import Pagination, get_kb, idempotent, kb_access, kb_out, page
from ..deps import RequestCtx, require
from ..errors import bad_request

router = APIRouter(prefix="/api/v1/knowledge-bases", tags=["knowledge bases"])

Classification = Literal["public", "internal", "confidential", "restricted"]


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(None, max_length=2000)
    default_classification: Classification = "internal"
    visibility: Literal["organization", "restricted"] = "organization"
    auto_publish: bool = False
    language: str | None = Field(None, max_length=16)
    default_chunking_config_id: uuid.UUID | None = None


class KnowledgeBaseUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=120)
    description: str | None = Field(None, max_length=2000)
    default_classification: Classification | None = None
    visibility: Literal["organization", "restricted"] | None = None
    auto_publish: bool | None = None
    language: str | None = Field(None, max_length=16)
    default_chunking_config_id: uuid.UUID | None = None


class PermissionEntry(BaseModel):
    principal_type: Literal["user", "role"]
    user_id: uuid.UUID | None = None
    role_key: str | None = None
    access_level: Literal["read", "write", "manage"]


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60]
    return s or "kb"


def _counts(ctx: RequestCtx, kb_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict]:
    if not kb_ids:
        return {}
    rows = ctx.db.execute(text("""
        SELECT d.kb_id,
               count(*) FILTER (WHERE d.deleted_at IS NULL) AS documents,
               count(*) FILTER (WHERE d.deleted_at IS NULL AND d.status = 'indexed') AS indexed_documents,
               COALESCE(sum((SELECT count(*) FROM document_chunks c WHERE c.document_id = d.id AND c.published_revision_id IS NOT NULL))
                        FILTER (WHERE d.deleted_at IS NULL), 0) AS searchable_chunks
        FROM documents d WHERE d.kb_id = ANY(:ids) GROUP BY d.kb_id
    """), {"ids": kb_ids}).all()
    return {r.kb_id: {"documents": r.documents, "indexed_documents": r.indexed_documents,
                      "searchable_chunks": int(r.searchable_chunks)} for r in rows}


@router.get("", summary="List knowledge bases visible to the caller")
def list_kbs(q: str | None = Query(None, max_length=100), p: Pagination = Depends(),
             ctx: RequestCtx = Depends(require("knowledge.read"))) -> dict:
    stmt = select(KnowledgeBase).where(KnowledgeBase.deleted_at.is_(None))
    if q:
        stmt = stmt.where(KnowledgeBase.name.ilike(f"%{q}%"))
    total = ctx.db.scalar(select(func.count()).select_from(stmt.subquery()))
    kbs = ctx.db.scalars(stmt.order_by(KnowledgeBase.name).limit(p.limit).offset(p.offset)).all()
    counts = _counts(ctx, [k.id for k in kbs])
    items = [kb_out(k, {"access_level": kb_access(ctx.db, k), **counts.get(k.id, {"documents": 0, "indexed_documents": 0,
                                                                                    "searchable_chunks": 0})}) for k in kbs]
    return page(items, total, p)


@router.post("", status_code=201, summary="Create a knowledge base")
def create_kb(body: KnowledgeBaseCreate, ctx: RequestCtx = Depends(require("knowledge.create"))) -> dict:
    if CLASSIFICATION_LEVEL[body.default_classification] > ctx.principal.clearance_level:
        raise bad_request("classification_above_clearance", "Default classification cannot exceed your clearance")

    def run() -> dict:
        slug, n = _slug(body.name), 1
        while ctx.db.scalar(select(func.count()).select_from(KnowledgeBase).where(
                KnowledgeBase.org_id == ctx.org_id, KnowledgeBase.slug == slug, KnowledgeBase.deleted_at.is_(None))):
            n += 1
            slug = f"{_slug(body.name)}-{n}"
        kb = KnowledgeBase(org_id=ctx.org_id, name=body.name, slug=slug, description=body.description,
                           default_classification=body.default_classification, visibility=body.visibility,
                           auto_publish=body.auto_publish, language=body.language,
                           default_chunking_config_id=body.default_chunking_config_id, created_by=ctx.user_id)
        ctx.db.add(kb)
        ctx.db.flush()
        ctx.db.add(KnowledgeBasePermission(org_id=ctx.org_id, kb_id=kb.id, principal_type="user", user_id=ctx.user_id,
                                           access_level="manage", created_by=ctx.user_id))
        ctx.audit("knowledge_base.create", "knowledge_base", kb.id, details={"visibility": kb.visibility})
        ctx.db.commit()
        return kb_out(kb, {"access_level": 3, "documents": 0, "indexed_documents": 0, "searchable_chunks": 0})

    return idempotent(ctx, "kb.create", body.model_dump(), run)


@router.get("/{kb_id}", summary="Knowledge base details, grants and statistics")
def get_kb_detail(kb_id: uuid.UUID, ctx: RequestCtx = Depends(require("knowledge.read"))) -> dict:
    kb = get_kb(ctx, kb_id)
    level = kb_access(ctx.db, kb)
    perms = []
    if level >= 3 or ctx.principal.has("knowledge.update"):
        rows = ctx.db.execute(select(KnowledgeBasePermission, User.email, User.display_name, Role.key)
                              .outerjoin(User, User.id == KnowledgeBasePermission.user_id)
                              .outerjoin(Role, Role.id == KnowledgeBasePermission.role_id)
                              .where(KnowledgeBasePermission.kb_id == kb.id)).all()
        perms = [{"id": p.id, "principal_type": p.principal_type, "user_id": p.user_id, "user_email": email,
                  "user_name": name, "role_key": rkey, "access_level": p.access_level} for p, email, name, rkey in rows]
    cfg = ctx.db.get(ChunkingConfiguration, kb.default_chunking_config_id) if kb.default_chunking_config_id else None
    counts = _counts(ctx, [kb.id]).get(kb.id, {"documents": 0, "indexed_documents": 0, "searchable_chunks": 0})
    by_status = dict(ctx.db.execute(select(Document.status, func.count()).where(Document.kb_id == kb.id, Document.deleted_at.is_(None))
                                    .group_by(Document.status)).all())
    return kb_out(kb, {"access_level": level, "permissions": perms, **counts, "documents_by_status": by_status,
                       "default_chunking_config": {"id": cfg.id, "name": cfg.name, "strategy": cfg.strategy, "params": cfg.params} if cfg else None})


@router.patch("/{kb_id}", summary="Update a knowledge base")
def update_kb(kb_id: uuid.UUID, body: KnowledgeBaseUpdate, ctx: RequestCtx = Depends(require("knowledge.update"))) -> dict:
    data = body.model_dump(exclude_unset=True)
    need = "manage" if {"visibility", "auto_publish", "default_classification"} & set(data) else "write"
    kb = get_kb(ctx, kb_id, need)
    if "default_classification" in data and CLASSIFICATION_LEVEL[data["default_classification"]] > ctx.principal.clearance_level:
        raise bad_request("classification_above_clearance", "Default classification cannot exceed your clearance")
    for k, v in data.items():
        setattr(kb, k, v)
    kb.updated_at = utcnow()
    ctx.audit("knowledge_base.update", "knowledge_base", kb.id, details={"fields": sorted(data)})
    ctx.db.commit()
    return kb_out(kb, {"access_level": kb_access(ctx.db, kb)})


@router.put("/{kb_id}/permissions", summary="Replace knowledge base access grants")
def set_permissions(kb_id: uuid.UUID, entries: list[PermissionEntry], ctx: RequestCtx = Depends(require("knowledge.update"))) -> dict:
    kb = get_kb(ctx, kb_id, "manage")
    if len(entries) > 200:
        raise bad_request("too_many_entries", "At most 200 grants")
    ctx.db.execute(delete(KnowledgeBasePermission).where(KnowledgeBasePermission.kb_id == kb.id))
    keep_manager = False
    for e in entries:
        if e.principal_type == "user":
            if not e.user_id:
                raise bad_request("invalid_grant", "user_id is required for user grants")
            keep_manager |= e.user_id == ctx.user_id and e.access_level == "manage"
            ctx.db.add(KnowledgeBasePermission(org_id=ctx.org_id, kb_id=kb.id, principal_type="user", user_id=e.user_id,
                                               access_level=e.access_level, created_by=ctx.user_id))
        else:
            role = ctx.db.scalar(select(Role).where(Role.key == e.role_key))
            if role is None:
                raise bad_request("unknown_role", f"Unknown role '{e.role_key}'")
            ctx.db.add(KnowledgeBasePermission(org_id=ctx.org_id, kb_id=kb.id, principal_type="role", role_id=role.id,
                                               access_level=e.access_level, created_by=ctx.user_id))
    if not keep_manager:  # never lock yourself out of a knowledge base you manage
        ctx.db.add(KnowledgeBasePermission(org_id=ctx.org_id, kb_id=kb.id, principal_type="user", user_id=ctx.user_id,
                                           access_level="manage", created_by=ctx.user_id))
    ctx.audit("knowledge_base.permissions", "knowledge_base", kb.id, details={"grants": len(entries)})
    ctx.db.commit()
    return get_kb_detail(kb_id, ctx)


@router.delete("/{kb_id}", status_code=204, summary="Delete a knowledge base (documents are removed from search)")
def delete_kb(kb_id: uuid.UUID, ctx: RequestCtx = Depends(require("knowledge.delete"))) -> None:
    kb = get_kb(ctx, kb_id, "manage")
    now = utcnow()
    docs = ctx.db.scalars(select(Document).where(Document.kb_id == kb.id, Document.deleted_at.is_(None))).all()
    for d in docs:
        d.deleted_at, d.status, d.active_version_id = now, "archived", None
        ctx.db.execute(delete(ChunkEmbedding).where(ChunkEmbedding.document_id == d.id))
        set_ids = ctx.db.scalars(select(ChunkSet.id).where(ChunkSet.document_id == d.id)).all()
        if set_ids:
            ctx.db.query(DocumentChunk).filter(DocumentChunk.chunk_set_id.in_(set_ids)).update(
                {DocumentChunk.published_revision_id: None}, synchronize_session=False)
    kb.deleted_at = now
    ctx.audit("knowledge_base.delete", "knowledge_base", kb.id, details={"documents_archived": len(docs)})
    ctx.db.commit()
    if docs:
        from shared.celery_client import TASK_PURGE_DOCUMENT, enqueue
        from shared.config import get_settings

        if get_settings().document_purge_after_days == 0:
            for d in docs:
                enqueue(TASK_PURGE_DOCUMENT, str(ctx.org_id), str(d.id))
