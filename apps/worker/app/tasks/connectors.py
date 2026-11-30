"""Connector synchronization: full or incremental, with version tracking and deletion handling."""
from __future__ import annotations

import hashlib
import io
import uuid
from pathlib import Path

from sqlalchemy import delete, select

from connectors.base import ConnectorNotConfigured, map_permissions
from connectors.implementations import build_connector
from security.file_validation import ALLOWED
from shared.celery_client import TASK_CONNECTOR_SYNC, TASK_PROCESS_VERSION, enqueue_after_commit
from shared.config import get_settings
from shared.jobs import add_event, create_job, set_stage
from shared.models import (
    ChunkEmbedding,
    ChunkSet,
    Connector,
    ConnectorSyncRun,
    Document,
    DocumentAcl,
    DocumentChunk,
    DocumentVersion,
    IngestionJob,
    Role,
    utcnow,
)
from shared.storage import get_storage, quarantine_key

from ..celery_app import app
from .common import finish_job, log, org_session


def archive_document(s, doc: Document, reason: str) -> None:
    """Remove a document from search immediately (vectors deleted, sets superseded)."""
    now = utcnow()
    doc.deleted_at, doc.status, doc.status_detail, doc.active_version_id = now, "archived", reason, None
    set_ids = s.scalars(select(ChunkSet.id).where(ChunkSet.document_id == doc.id)).all()
    for cs in s.scalars(select(ChunkSet).where(ChunkSet.document_id == doc.id, ChunkSet.status.in_(("draft", "published")))):
        cs.status = "superseded" if cs.status == "published" else "discarded"
    if set_ids:
        s.query(DocumentChunk).filter(DocumentChunk.chunk_set_id.in_(set_ids)).update(
            {DocumentChunk.published_revision_id: None}, synchronize_session=False)
    s.execute(delete(ChunkEmbedding).where(ChunkEmbedding.document_id == doc.id))


@app.task(name=TASK_CONNECTOR_SYNC, bind=True, max_retries=2, acks_late=True)
def connector_sync(self, org_id: str, job_id: str) -> None:
    settings = get_settings()
    storage = get_storage()
    with org_session(org_id) as s:
        job = s.get(IngestionJob, uuid.UUID(job_id))
        if job is None or job.status in ("succeeded", "cancelled"):
            return
        conn = s.get(Connector, job.connector_id)
        mode = job.params.get("mode", "incremental")
        job.status, job.started_at, job.attempts = "running", utcnow(), job.attempts + 1
        run = ConnectorSyncRun(org_id=conn.org_id, connector_id=conn.id, job_id=job.id, mode=mode, triggered_by=job.created_by)
        s.add(run)
        s.flush()
        run_id = run.id
        connector_type, config, cursor = conn.connector_type, dict(conn.config), dict(conn.sync_cursor or {})
        mapping, default_cls = dict(conn.permission_mapping or {}), conn.default_classification
        kb_id, conn_id = conn.kb_id, conn.id
        secret = _resolve_secret(conn.secret_ref)
        set_stage(s, job, "listing", 5, f"{mode} sync started")

    counts = {"items_seen": 0, "items_created": 0, "items_updated": 0, "items_unchanged": 0, "items_deleted": 0, "items_failed": 0}
    try:
        hosts = tuple(h.strip() for h in settings.connector_allowed_hosts.split(",") if h.strip())
        connector = build_connector(connector_type, config, secret, fixture_root=settings.connector_fixture_dir,
                                    allowed_hosts=hosts, allow_private=settings.connector_allow_private_networks)
        connector.validate_config()
        batch = connector.sync(mode if connector.supports_incremental else "full", cursor)
        seen: set[str] = set()
        for item in batch.items:
            counts["items_seen"] += 1
            seen.add(item.external_id)
            try:
                with org_session(org_id) as s:
                    _apply_item(s, storage, org_id, kb_id, conn_id, item, mapping, default_cls, counts, job_id)
            except Exception as exc:  # noqa: BLE001 - one bad item must not stop the sync
                counts["items_failed"] += 1
                with org_session(org_id) as s:
                    add_event(s, s.get(IngestionJob, uuid.UUID(job_id)), f"Item failed: {type(exc).__name__}",
                              level="warning", data={"external_id": hashlib.sha256(item.external_id.encode()).hexdigest()[:16]})
        with org_session(org_id) as s:
            if batch.complete_listing:
                stale = s.scalars(select(Document).where(Document.connector_id == conn_id, Document.deleted_at.is_(None))).all()
                for d in stale:
                    if d.source_external_id not in seen:
                        archive_document(s, d, "Removed from source")
                        counts["items_deleted"] += 1
            conn = s.get(Connector, conn_id)
            conn.sync_cursor, conn.last_sync_at, conn.last_sync_status = batch.next_cursor, utcnow(), "succeeded"
            run = s.get(ConnectorSyncRun, run_id)
            for k, v in counts.items():
                setattr(run, k, v)
            run.status, run.finished_at = "succeeded", utcnow()
        finish_job(org_id, job_id, "succeeded", result=counts)
    except ConnectorNotConfigured as exc:
        _fail_run(org_id, run_id, conn_id, counts, str(exc))
        finish_job(org_id, job_id, "failed", error_code="connector_not_configured", error=str(exc))
    except Exception as exc:  # noqa: BLE001
        log.exception("connector sync failed", job_id=job_id)
        _fail_run(org_id, run_id, conn_id, counts, type(exc).__name__ + ": " + str(exc)[:300])
        finish_job(org_id, job_id, "failed", error_code="connector_sync_failed", error=str(exc)[:500])


def _fail_run(org_id: str, run_id: uuid.UUID, conn_id: uuid.UUID, counts: dict, error: str) -> None:
    with org_session(org_id) as s:
        run = s.get(ConnectorSyncRun, run_id)
        for k, v in counts.items():
            setattr(run, k, v)
        run.status, run.finished_at, run.error_message = "failed", utcnow(), error
        conn = s.get(Connector, conn_id)
        conn.last_sync_at, conn.last_sync_status = utcnow(), "failed"


def _resolve_secret(ref: str | None) -> str | None:
    """Secret references point at mounted secret files (/run/secrets/<name>); values are never stored in the DB."""
    if not ref:
        return None
    path = Path("/run/secrets") / Path(ref).name
    return path.read_text().strip() if path.exists() else None


def _apply_item(s, storage, org_id, kb_id, conn_id, item, mapping, default_cls, counts, parent_job_id) -> None:  # noqa: ANN001
    doc = s.scalar(select(Document).where(Document.connector_id == conn_id, Document.source_external_id == item.external_id,
                                          Document.deleted_at.is_(None)))
    if item.deleted:
        if doc:
            archive_document(s, doc, "Deleted in source")
            counts["items_deleted"] += 1
        return
    ext = Path(item.filename).suffix.lower()
    if ext not in ALLOWED:
        raise ValueError("unsupported file type from connector")
    decision = map_permissions(item, mapping, default_cls)
    if doc is not None and doc.sha256 == item.checksum:
        counts["items_unchanged"] += 1
        return
    if doc is None:
        doc = Document(org_id=uuid.UUID(org_id), kb_id=kb_id, title=item.title[:300], source_type="connector",
                       original_filename=item.filename, mime_type=ALLOWED[ext][1], file_size=len(item.content),
                       source_uri=item.source_uri, source_external_id=item.external_id, connector_id=conn_id,
                       sha256=item.checksum, classification=decision.classification, status="uploaded",
                       metadata_={**item.metadata, "title_from_user": True})
        s.add(doc)
        s.flush()
        number = 1
        counts["items_created"] += 1
    else:
        number = (s.scalar(select(DocumentVersion.version_number).where(DocumentVersion.document_id == doc.id)
                           .order_by(DocumentVersion.version_number.desc()).limit(1)) or 0) + 1
        doc.sha256, doc.file_size, doc.status, doc.classification = item.checksum, len(item.content), "uploaded", decision.classification
        counts["items_updated"] += 1
    s.execute(delete(DocumentAcl).where(DocumentAcl.document_id == doc.id))
    for key in decision.acl_role_keys:
        role = s.scalar(select(Role).where(Role.key == key))
        if role:
            s.add(DocumentAcl(org_id=doc.org_id, document_id=doc.id, principal_type="role", role_id=role.id))
    ver = DocumentVersion(org_id=doc.org_id, document_id=doc.id, version_number=number, sha256=item.checksum,
                          file_size=len(item.content), mime_type=doc.mime_type, original_filename=item.filename)
    s.add(ver)
    s.flush()
    ver.quarantine_key = quarantine_key(org_id, doc.id, ver.id)
    storage.put_file(ver.quarantine_key, io.BytesIO(item.content))
    doc.latest_version_id = ver.id
    job = create_job(s, doc.org_id, "ingest", document_id=doc.id, document_version_id=ver.id,
                     params={"source": "connector", "parent_job_id": parent_job_id})
    s.flush()
    enqueue_after_commit(s, TASK_PROCESS_VERSION, str(doc.org_id), str(job.id))
