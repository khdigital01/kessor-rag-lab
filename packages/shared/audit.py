"""Append-only audit events. Details must never contain document content or raw queries."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from .models import AuditEvent


def record_audit(
    session: Session,
    action: str,
    *,
    org_id: uuid.UUID | None,
    actor_user_id: uuid.UUID | None = None,
    actor_type: str = "user",
    resource_type: str | None = None,
    resource_id: Any = None,
    outcome: str = "success",
    ip: str | None = None,
    user_agent: str | None = None,
    request_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditEvent(
            org_id=org_id,
            actor_user_id=actor_user_id,
            actor_type=actor_type,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id is not None else None,
            outcome=outcome,
            ip=ip,
            user_agent=(user_agent or "")[:300] or None,
            request_id=request_id,
            details=details or {},
        )
    )
