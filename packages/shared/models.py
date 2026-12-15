"""SQLAlchemy 2 ORM models. The authoritative DDL (including RLS policies, generated
columns and indexes) lives in infra/migrations; these mappings mirror it.

All ids are UUIDs generated client-side and all timestamps are UTC, so INSERTs never need
RETURNING (which would otherwise be subject to SELECT row-level-security policies).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIM = 1024


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id() -> uuid.UUID:
    return uuid.uuid4()


class Base(DeclarativeBase):
    __mapper_args__ = {"eager_defaults": False}
    type_annotation_map = {dict[str, Any]: JSONB, uuid.UUID: UUID(as_uuid=True)}


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)


def created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


def updated() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


def jsonb() -> Mapped[dict[str, Any]]:
    return mapped_column(JSONB, default=dict, nullable=False)


# ------------------------------------------------------------------ identity
class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = pk()
    slug: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    settings: Mapped[dict[str, Any]] = jsonb()
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    oidc_subject: Mapped[str] = mapped_column(String, unique=True)
    email: Mapped[str | None] = mapped_column(String)
    display_name: Mapped[str | None] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


class LocalCredential(Base):
    """Local username/password account (see migration 0004). Never serialized to clients."""

    __tablename__ = "local_credentials"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    username: Mapped[str] = mapped_column(String)
    password_hash: Mapped[str] = mapped_column(String)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)
    password_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[uuid.UUID] = pk()
    key: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    description: Mapped[str | None] = mapped_column(Text)
    is_system: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = created()


class Permission(Base):
    __tablename__ = "permissions"
    id: Mapped[uuid.UUID] = pk()
    key: Mapped[str] = mapped_column(String, unique=True)
    description: Mapped[str | None] = mapped_column(Text)


class RolePermission(Base):
    __tablename__ = "role_permissions"
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    permission_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True)


class Membership(Base):
    __tablename__ = "memberships"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    clearance: Mapped[str] = mapped_column(String, default="internal")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    managed_by_idp: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


class MembershipRole(Base):
    __tablename__ = "membership_roles"
    membership_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roles.id"), primary_key=True)
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()


# ------------------------------------------------------------------ knowledge
class KnowledgeBase(Base):
    __tablename__ = "knowledge_bases"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(String)
    slug: Mapped[str] = mapped_column(String)
    description: Mapped[str | None] = mapped_column(Text)
    default_classification: Mapped[str] = mapped_column(String, default="internal")
    visibility: Mapped[str] = mapped_column(String, default="organization")
    auto_publish: Mapped[bool] = mapped_column(Boolean, default=False)
    default_chunking_config_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    language: Mapped[str | None] = mapped_column(String)
    settings: Mapped[dict[str, Any]] = jsonb()
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KnowledgeBasePermission(Base):
    __tablename__ = "knowledge_base_permissions"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kb_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    principal_type: Mapped[str] = mapped_column(String)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    role_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    access_level: Mapped[str] = mapped_column(String)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()


class ChunkingConfiguration(Base):
    __tablename__ = "chunking_configurations"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kb_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(String)
    description: Mapped[str | None] = mapped_column(Text)
    strategy: Mapped[str] = mapped_column(String)
    params: Mapped[dict[str, Any]] = jsonb()
    tokenizer: Mapped[str] = mapped_column(String, default="bge-m3")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


class Connector(Base):
    __tablename__ = "connectors"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kb_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(String)
    connector_type: Mapped[str] = mapped_column(String)
    config: Mapped[dict[str, Any]] = jsonb()
    secret_ref: Mapped[str | None] = mapped_column(String)
    permission_mapping: Mapped[dict[str, Any]] = jsonb()
    default_classification: Mapped[str] = mapped_column(String, default="internal")
    sync_interval_minutes: Mapped[int | None] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sync_cursor: Mapped[dict[str, Any]] = jsonb()
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_status: Mapped[str | None] = mapped_column(String)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kb_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    title: Mapped[str] = mapped_column(String)
    source_type: Mapped[str] = mapped_column(String, default="upload")
    original_filename: Mapped[str | None] = mapped_column(String)
    mime_type: Mapped[str | None] = mapped_column(String)
    file_size: Mapped[int | None] = mapped_column(BigInteger)
    source_uri: Mapped[str | None] = mapped_column(String)
    source_external_id: Mapped[str | None] = mapped_column(String)
    connector_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    storage_key: Mapped[str | None] = mapped_column(String)
    sha256: Mapped[str | None] = mapped_column(String)
    language: Mapped[str | None] = mapped_column(String)
    classification: Mapped[str] = mapped_column(String, default="internal")
    status: Mapped[str] = mapped_column(String, default="uploaded")
    status_detail: Mapped[str | None] = mapped_column(Text)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    active_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    latest_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    sensitive_flags: Mapped[dict[str, Any]] = jsonb()
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    version_number: Mapped[int] = mapped_column(Integer)
    storage_key: Mapped[str | None] = mapped_column(String)
    quarantine_key: Mapped[str | None] = mapped_column(String)
    sha256: Mapped[str] = mapped_column(String)
    file_size: Mapped[int | None] = mapped_column(BigInteger)
    mime_type: Mapped[str | None] = mapped_column(String)
    original_filename: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="uploaded")
    status_detail: Mapped[str | None] = mapped_column(Text)
    extracted_text: Mapped[str | None] = mapped_column(Text)
    extraction_artifact_key: Mapped[str | None] = mapped_column(String)
    extraction_metadata: Mapped[dict[str, Any]] = jsonb()
    page_count: Mapped[int | None] = mapped_column(Integer)
    language: Mapped[str | None] = mapped_column(String)
    char_count: Mapped[int | None] = mapped_column(Integer)
    token_count: Mapped[int | None] = mapped_column(Integer)
    scan_result: Mapped[dict[str, Any]] = jsonb()
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentAcl(Base):
    __tablename__ = "document_acls"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    principal_type: Mapped[str] = mapped_column(String)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    role_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    access: Mapped[str] = mapped_column(String, default="read")
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()


class DocumentSection(Base):
    __tablename__ = "document_sections"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    ordinal: Mapped[int] = mapped_column(Integer)
    level: Mapped[int] = mapped_column(Integer, default=0)
    heading: Mapped[str | None] = mapped_column(Text)
    heading_path: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    section_type: Mapped[str] = mapped_column(String, default="section")
    start_offset: Mapped[int] = mapped_column(Integer)
    end_offset: Mapped[int] = mapped_column(Integer)
    page_start: Mapped[int | None] = mapped_column(Integer)
    page_end: Mapped[int | None] = mapped_column(Integer)
    sheet_name: Mapped[str | None] = mapped_column(String)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = created()


class ChunkSet(Base):
    __tablename__ = "chunk_sets"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kb_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    configuration_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    config_snapshot: Mapped[dict[str, Any]] = jsonb()
    strategy: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="draft")
    stats: Mapped[dict[str, Any]] = jsonb()
    source_chunk_set_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kb_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    chunk_set_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    chunk_index: Mapped[int] = mapped_column(Integer)
    parent_chunk_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    chunk_role: Mapped[str] = mapped_column(String, default="standard")
    heading: Mapped[str | None] = mapped_column(Text)
    heading_path: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    original_content: Mapped[str] = mapped_column(Text)
    reviewed_content: Mapped[str | None] = mapped_column(Text)
    context_prefix: Mapped[str] = mapped_column(Text, default="")
    token_count: Mapped[int] = mapped_column(Integer)
    char_count: Mapped[int] = mapped_column(Integer)
    start_offset: Mapped[int | None] = mapped_column(Integer)
    end_offset: Mapped[int | None] = mapped_column(Integer)
    source_page: Mapped[int | None] = mapped_column(Integer)
    source_page_end: Mapped[int | None] = mapped_column(Integer)
    source_section: Mapped[str | None] = mapped_column(Text)
    strategy: Mapped[str] = mapped_column(String)
    configuration_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    content_checksum: Mapped[str] = mapped_column(String)
    review_status: Mapped[str] = mapped_column(String, default="pending")
    embedding_status: Mapped[str] = mapped_column(String, default="not_embedded")
    current_revision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    published_revision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    duplicate_of_chunk_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    duplicate_kind: Mapped[str | None] = mapped_column(String)
    sensitive_flags: Mapped[dict[str, Any]] = jsonb()
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict, nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()

    @property
    def content(self) -> str:
        return self.reviewed_content if self.reviewed_content is not None else self.original_content


class ChunkRevision(Base):
    __tablename__ = "chunk_revisions"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    chunk_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    revision_number: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    context_prefix: Mapped[str] = mapped_column(Text, default="")
    heading: Mapped[str | None] = mapped_column(Text)
    content_checksum: Mapped[str] = mapped_column(String)
    token_count: Mapped[int] = mapped_column(Integer)
    char_count: Mapped[int] = mapped_column(Integer)
    change_type: Mapped[str] = mapped_column(String)
    reason: Mapped[str | None] = mapped_column(Text)
    keyword_aux: Mapped[str] = mapped_column(Text, default="")
    identifiers: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()


class EmbeddingModel(Base):
    __tablename__ = "embedding_models"
    id: Mapped[uuid.UUID] = pk()
    key: Mapped[str] = mapped_column(String, unique=True)
    provider: Mapped[str] = mapped_column(String, default="local")
    model_name: Mapped[str] = mapped_column(String)
    revision: Mapped[str] = mapped_column(String)
    dimension: Mapped[int] = mapped_column(Integer)
    normalization: Mapped[str] = mapped_column(String, default="l2")
    distance_metric: Mapped[str] = mapped_column(String, default="cosine")
    max_tokens: Mapped[int] = mapped_column(Integer)
    pooling: Mapped[str | None] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    vector_column: Mapped[str] = mapped_column(String, default="embedding")
    created_at: Mapped[datetime] = created()


class ChunkEmbedding(Base):
    __tablename__ = "chunk_embeddings"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    chunk_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    revision_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    model_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    model_revision: Mapped[str] = mapped_column(String)
    dimension: Mapped[int] = mapped_column(Integer)
    normalization: Mapped[str] = mapped_column(String)
    content_checksum: Mapped[str] = mapped_column(String)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
    created_at: Mapped[datetime] = created()


# ------------------------------------------------------------------ processing
class IngestionJob(Base):
    __tablename__ = "ingestion_jobs"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    job_type: Mapped[str] = mapped_column(String)
    document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    document_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    chunk_set_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    connector_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(String, default="queued")
    stage: Mapped[str | None] = mapped_column(String)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    celery_task_id: Mapped[str | None] = mapped_column(String)
    error_code: Mapped[str | None] = mapped_column(String)
    error_message: Mapped[str | None] = mapped_column(Text)
    params: Mapped[dict[str, Any]] = jsonb()
    result: Mapped[dict[str, Any]] = jsonb()
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = updated()


class EmbeddingJob(Base):
    __tablename__ = "embedding_jobs"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    chunk_set_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    model_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(String, default="queued")
    total_chunks: Mapped[int] = mapped_column(Integer, default=0)
    embedded_chunks: Mapped[int] = mapped_column(Integer, default=0)
    reused_chunks: Mapped[int] = mapped_column(Integer, default=0)
    failed_chunks: Mapped[int] = mapped_column(Integer, default=0)
    batch_size: Mapped[int] = mapped_column(Integer, default=16)
    publish_on_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProcessingEvent(Base):
    __tablename__ = "processing_events"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    level: Mapped[str] = mapped_column(String, default="info")
    stage: Mapped[str | None] = mapped_column(String)
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = jsonb()
    created_at: Mapped[datetime] = created()


class ConnectorSyncRun(Base):
    __tablename__ = "connector_sync_runs"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    connector_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    mode: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="running")
    items_seen: Mapped[int] = mapped_column(Integer, default=0)
    items_created: Mapped[int] = mapped_column(Integer, default=0)
    items_updated: Mapped[int] = mapped_column(Integer, default=0)
    items_unchanged: Mapped[int] = mapped_column(Integer, default=0)
    items_deleted: Mapped[int] = mapped_column(Integer, default=0)
    items_failed: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = jsonb()
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    started_at: Mapped[datetime] = created()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ------------------------------------------------------------------ evaluation
class EvaluationDataset(Base):
    __tablename__ = "evaluation_datasets"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kb_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(String)
    description: Mapped[str | None] = mapped_column(Text)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()


class EvaluationQuery(Base):
    __tablename__ = "evaluation_queries"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    dataset_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    query_text: Mapped[str] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String)
    category: Mapped[str | None] = mapped_column(String)
    expected_document_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), default=list)
    expected_chunk_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), default=list)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()


class RelevanceJudgment(Base):
    __tablename__ = "relevance_judgments"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    query_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    target_type: Mapped[str] = mapped_column(String)
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    section_match: Mapped[str | None] = mapped_column(Text)
    grade: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String, default="manual")
    judged_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    dataset_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    method: Mapped[str] = mapped_column(String)
    params: Mapped[dict[str, Any]] = jsonb()
    k: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String, default="running")
    metrics: Mapped[dict[str, Any]] = jsonb()
    per_query: Mapped[list[Any]] = mapped_column(JSONB, default=list, nullable=False)
    index_coverage: Mapped[dict[str, Any]] = jsonb()
    error_message: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    started_at: Mapped[datetime] = created()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SearchTestRun(Base):
    __tablename__ = "search_test_runs"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    query_text: Mapped[str] = mapped_column(Text)
    query_language: Mapped[str | None] = mapped_column(String)
    method: Mapped[str] = mapped_column(String)
    params: Mapped[dict[str, Any]] = jsonb()
    filters: Mapped[dict[str, Any]] = jsonb()
    result_count: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    timings: Mapped[dict[str, Any]] = jsonb()
    embedding_model_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    compare_group_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    evaluation_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created()


class SearchTestResult(Base):
    __tablename__ = "search_test_results"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    rank: Mapped[int] = mapped_column(Integer)
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    revision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    chunk_set_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    vector_score: Mapped[float | None] = mapped_column(Float)
    keyword_score: Mapped[float | None] = mapped_column(Float)
    hybrid_score: Mapped[float | None] = mapped_column(Float)
    feedback: Mapped[str | None] = mapped_column(String)
    feedback_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created()


# ------------------------------------------------------------------ administration
class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_type: Mapped[str] = mapped_column(String, default="user")
    action: Mapped[str] = mapped_column(String)
    resource_type: Mapped[str | None] = mapped_column(String)
    resource_id: Mapped[str | None] = mapped_column(String)
    outcome: Mapped[str] = mapped_column(String, default="success")
    ip: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(String)
    details: Mapped[dict[str, Any]] = jsonb()
    created_at: Mapped[datetime] = created()


class SystemSetting(Base):
    __tablename__ = "system_settings"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    key: Mapped[str] = mapped_column(String)
    value: Mapped[dict[str, Any]] = jsonb()
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    updated_at: Mapped[datetime] = updated()


class RagRequest(Base):
    """Chat / prompt-preview trace: operational metadata only (see migration 0006)."""
    __tablename__ = "rag_requests"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String)
    mode: Mapped[str] = mapped_column(String)
    search_mode: Mapped[str] = mapped_column(String)
    destination: Mapped[str] = mapped_column(String)
    provider: Mapped[str | None] = mapped_column(String)
    model: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    policy_decision: Mapped[str | None] = mapped_column(String)
    classification: Mapped[str | None] = mapped_column(String)
    external_transmission: Mapped[bool] = mapped_column(Boolean, default=False)
    question_sha256: Mapped[str] = mapped_column(String)
    question_chars: Mapped[int] = mapped_column(Integer)
    question_text: Mapped[str | None] = mapped_column(Text)
    selected_chunk_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), default=list)
    excluded: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    gateway: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    stages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    usage: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    error_code: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[datetime] = created()
