"""Celery worker and beat entry point: `celery -A app.celery_app worker|beat`."""
from __future__ import annotations

from celery.schedules import crontab
from celery.signals import worker_process_init

from shared.celery_client import get_celery
from shared.config import get_settings
from shared.logging_setup import configure_logging

settings = get_settings()
configure_logging(settings.service_name, settings.log_level)

app = get_celery()
app.conf.update(
    imports=("app.tasks.ingest", "app.tasks.embed", "app.tasks.connectors", "app.tasks.maintenance"),
    task_time_limit=3600,
    task_soft_time_limit=3300,
    worker_max_tasks_per_child=50,
    worker_send_task_events=False,
    beat_schedule_filename="/tmp/celerybeat-schedule",
    beat_schedule={
        "connector-sync-scheduler": {"task": "worker.maintenance.schedule_connector_syncs", "schedule": 300.0},
        "recover-stuck-jobs": {"task": "worker.maintenance.recover_stuck_jobs", "schedule": 600.0},
        "purge-deleted-documents": {"task": "worker.maintenance.purge_due_documents", "schedule": crontab(minute=15)},
        "retention-cleanup": {"task": "worker.maintenance.retention_cleanup", "schedule": crontab(hour=2, minute=30)},
    },
)


@worker_process_init.connect
def _reset_connections(**_: object) -> None:
    # Each forked worker process opens its own database connections.
    from shared.db import get_engine

    get_engine().dispose(close=False)
