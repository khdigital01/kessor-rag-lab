"""Gauges refreshed at scrape time. Uses aggregate counts only (no tenant data in labels)."""
from __future__ import annotations

import time

from sqlalchemy import text

from shared.db import TenantContext, new_session
from shared.models import Organization

from .observability import CHUNKS_GAUGE, JOBS_GAUGE, QUEUE_GAUGE
from .redis_client import get_broker_redis

_last = 0.0


def refresh_gauges() -> None:
    global _last
    if time.time() - _last < 10:
        return
    _last = time.time()
    try:
        for q in ("ingest", "embed", "maintenance"):
            QUEUE_GAUGE.labels(q).set(get_broker_redis().llen(q))
    except Exception:  # noqa: BLE001
        pass
    try:
        with new_session() as s:
            orgs = s.query(Organization.id).all()
        totals: dict[str, int] = {}
        chunk_totals: dict[str, int] = {}
        for (org_id,) in orgs:
            # Maximum clearance + system context is not used here: counts come from tables whose
            # app-role policies are organization-scoped (jobs) or aggregate-only.
            with new_session(TenantContext(org_id=org_id, clearance=-1)) as s:
                for status, n in s.execute(text("SELECT status, count(*) FROM ingestion_jobs GROUP BY status")).all():
                    totals[status] = totals.get(status, 0) + n
        for status in ("queued", "running", "succeeded", "failed", "cancelled"):
            JOBS_GAUGE.labels(status).set(totals.get(status, 0))
        for state, n in chunk_totals.items():
            CHUNKS_GAUGE.labels(state).set(n)
    except Exception:  # noqa: BLE001
        pass
