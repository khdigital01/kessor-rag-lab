"""FastAPI dependencies: authentication, CSRF, RBAC, tenant-scoped DB session, audit."""
from __future__ import annotations

import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from shared.audit import record_audit
from shared.db import new_session

from .auth.oidc import SESSION_COOKIE, AuthError, load_session, verify_token
from .auth.principal import Principal, load_principal, provision
from .errors import ApiError
from .redis_client import get_redis

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Reachable while a temporary password must still be changed.
PASSWORD_CHANGE_PATHS = {"/api/v1/me", "/api/v1/auth/change-password", "/api/v1/auth/logout"}


def _client_ip(request: Request) -> str | None:
    fwd = request.headers.get("x-real-ip") or (request.headers.get("x-forwarded-for", "").split(",")[0].strip())
    return fwd or (request.client.host if request.client else None)


def get_principal(request: Request) -> Principal:
    cached = getattr(request.state, "principal", None)
    if cached is not None:
        return cached
    auth = request.headers.get("authorization", "")
    try:
        if auth.lower().startswith("bearer "):
            from shared.config import get_settings

            claims = verify_token(auth[7:].strip(), audience=get_settings().oidc_audience)
            claims["_from_bearer"] = True
            uid, oid = provision(claims)
            p = load_principal(uid, oid)
            p.auth_method = "bearer"
        else:
            sid = request.cookies.get(SESSION_COOKIE)
            data = load_session(sid) if sid else None
            if not data:
                raise ApiError(401, "unauthenticated", "Sign in required")
            import uuid

            p = load_principal(uuid.UUID(data["uid"]), uuid.UUID(data["org"]))
            p.session_id, p.csrf_token, p.id_token = sid, data["csrf"], data.get("idt")
            if data.get("auth") == "local" and data.get("pwv") != p.password_version:
                # The password was changed or reset after this session started.
                from .auth.oidc import destroy_session

                destroy_session(sid)
                raise ApiError(401, "session_revoked", "Your password was changed. Sign in again.")
            if p.must_change_password and request.url.path not in PASSWORD_CHANGE_PATHS:
                raise ApiError(403, "password_change_required", "Change your temporary password to continue")
            if request.method in UNSAFE_METHODS:
                sent = request.headers.get("x-csrf-token", "")
                if not sent or not secrets.compare_digest(sent, data["csrf"]):
                    raise ApiError(403, "csrf_failed", "Missing or invalid CSRF token")
    except AuthError as exc:
        raise ApiError(401, exc.code, str(exc)) from exc
    request.state.principal = p
    return p


@dataclass
class RequestCtx:
    principal: Principal
    db: Session
    request: Request

    @property
    def org_id(self):  # noqa: ANN201
        return self.principal.org_id

    @property
    def user_id(self):  # noqa: ANN201
        return self.principal.user_id

    def audit(self, action: str, resource_type: str | None = None, resource_id: Any = None, outcome: str = "success",
              details: dict[str, Any] | None = None) -> None:
        record_audit(
            self.db, action, org_id=self.principal.org_id, actor_user_id=self.principal.user_id,
            resource_type=resource_type, resource_id=resource_id, outcome=outcome,
            ip=_client_ip(self.request), user_agent=self.request.headers.get("user-agent"),
            request_id=getattr(self.request.state, "request_id", None), details=details,
        )


def _db_for(principal: Principal) -> Iterator[Session]:
    session = new_session(principal.tenant())
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def require(*perms: str):  # noqa: ANN201
    """Dependency factory: authenticated principal holding ALL of `perms`, plus a tenant session."""

    def dep(request: Request, principal: Principal = Depends(get_principal)) -> Iterator[RequestCtx]:
        missing = [p for p in perms if not principal.has(p)]
        if missing:
            _audit_denied(principal, request, missing)
            raise ApiError(403, "forbidden", "You do not have permission to do this", {"missing_permissions": missing})
        yield from _ctx(principal, request)

    return dep


def require_any(*perms: str):  # noqa: ANN201
    def dep(request: Request, principal: Principal = Depends(get_principal)) -> Iterator[RequestCtx]:
        if not any(principal.has(p) for p in perms):
            _audit_denied(principal, request, list(perms))
            raise ApiError(403, "forbidden", "You do not have permission to do this", {"any_of": list(perms)})
        yield from _ctx(principal, request)

    return dep


def _ctx(principal: Principal, request: Request) -> Iterator[RequestCtx]:
    for session in _db_for(principal):
        yield RequestCtx(principal=principal, db=session, request=request)


def _audit_denied(principal: Principal, request: Request, missing: list[str]) -> None:
    with new_session(principal.tenant()) as s:
        record_audit(s, "authz.denied", org_id=principal.org_id, actor_user_id=principal.user_id, outcome="denied",
                     resource_type="endpoint", resource_id=request.scope.get("route").path if request.scope.get("route") else None,
                     ip=_client_ip(request), request_id=getattr(request.state, "request_id", None),
                     details={"missing": missing, "method": request.method})
        s.commit()


def rate_limit(principal: Principal, bucket: str, per_minute: int) -> None:
    import time

    key = f"rl:{bucket}:{principal.user_id}:{int(time.time() // 60)}"
    r = get_redis()
    n = r.incr(key)
    if n == 1:
        r.expire(key, 70)
    if n > per_minute:
        raise ApiError(429, "rate_limited", f"Too many requests; limit is {per_minute} per minute")
