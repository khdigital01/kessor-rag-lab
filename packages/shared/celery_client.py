"""Celery application configuration shared by the API (producer) and worker (consumer)."""
from __future__ import annotations

from functools import lru_cache

from celery import Celery

from .config import get_settings

QUEUE_INGEST = "ingest"
QUEUE_EMBED = "embed"
QUEUE_MAINTENANCE = "maintenance"

TASK_PROCESS_VERSION = "worker.process_document_version"
TASK_EMBED = "worker.embed_chunks"
TASK_CONNECTOR_SYNC = "worker.connector_sync"
TASK_PURGE_DOCUMENT = "worker.purge_document"

TASK_ROUTES = {
    TASK_PROCESS_VERSION: {"queue": QUEUE_INGEST},
    TASK_CONNECTOR_SYNC: {"queue": QUEUE_INGEST},
    TASK_EMBED: {"queue": QUEUE_EMBED},
    TASK_PURGE_DOCUMENT: {"queue": QUEUE_MAINTENANCE},
    "worker.maintenance.*": {"queue": QUEUE_MAINTENANCE},
}


@lru_cache
def get_celery() -> Celery:
    s = get_settings()
    app = Celery("askbase", broker=s.redis_url(0))
    app.conf.update(
        task_routes=TASK_ROUTES,
        task_default_queue=QUEUE_INGEST,
        task_serializer="json",
        accept_content=["json"],
        result_backend=None,
        task_ignore_result=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        broker_transport_options={"visibility_timeout": 3600},
        timezone="UTC",
        enable_utc=True,
    )
    return app


def enqueue(task_name: str, *args: str, countdown: int | None = None) -> str:
    """Send a task by name; arguments are ids only (never document content)."""
    result = get_celery().send_task(task_name, args=list(args), countdown=countdown)
    return result.id


def enqueue_after_commit(session, task_name: str, *args: str) -> None:  # noqa: ANN001
    """Enqueue only once the job row is committed, so the worker can always see it."""
    from .db import after_commit

    after_commit(session, lambda: enqueue(task_name, *args))
