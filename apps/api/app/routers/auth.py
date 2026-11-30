"""Sign-in: local username/password (default) and OIDC single sign-on (optional, feature flag),
sign-out, password change and the current-user endpoint."""
from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from security.passwords import password_problems, verify_password
from shared.audit import record_audit
from shared.config import get_settings
from shared.db import new_session, plain_session
from shared.models import LocalCredential

from ..auth.local import authenticate, set_password
from ..auth.oidc import (
    SESSION_COOKIE,
    AuthError,
    begin_login,
    complete_login,
    create_session,
    destroy_session,
    logout_url,
    safe_next,
    update_session,
)
from ..auth.principal import Principal, load_principal, provision
from ..deps import _client_ip, get_principal, rate_limit
from ..errors import ApiError
from ..redis_client import get_redis

router = APIRouter(tags=["authentication"])


class LocalLoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    next: str | None = Field(None, max_length=512)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


def _login_rate_limit(request: Request) -> None:
    ip = _client_ip(request) or "unknown"
    key = f"rl:login:{ip}"
    n = get_redis().incr(key)
    if n == 1:
        get_redis().expire(key, 60)
    if n > get_settings().rate_limit_login_per_min:
        raise ApiError(429, "rate_limited", "Too many sign-in attempts")


def _set_cookie(resp, sid: str) -> None:  # noqa: ANN001
    s = get_settings()
    resp.set_cookie(SESSION_COOKIE, sid, httponly=True, secure=s.cookie_secure, samesite="lax", path="/", max_age=s.session_ttl_s)


@router.get("/api/v1/auth/config", summary="Available sign-in methods (public)")
def auth_config() -> dict:
    s = get_settings()
    return {"local_login": s.auth_local_enabled, "sso": s.auth_sso_enabled, "sso_label": s.sso_label}


# ------------------------------------------------------------------ local accounts
@router.post("/api/v1/auth/local-login", summary="Sign in with a local username and password")
def local_login(body: LocalLoginIn, request: Request) -> JSONResponse:
    # JSON body only: a cross-site form cannot send it without a CORS preflight (login CSRF).
    if not get_settings().auth_local_enabled:
        raise ApiError(404, "local_login_disabled", "Local sign-in is disabled; use single sign-on")
    _login_rate_limit(request)
    user_ref = hashlib.sha256(body.username.strip().lower().encode()).hexdigest()[:16]
    try:
        res = authenticate(body.username, body.password)
        principal = load_principal(res.user_id, res.org_id)
    except AuthError as exc:
        with plain_session() as s:
            record_audit(s, "auth.login", org_id=None, outcome="failure", ip=_client_ip(request),
                         user_agent=request.headers.get("user-agent"), request_id=getattr(request.state, "request_id", None),
                         details={"method": "local", "code": exc.code, "user_ref": user_ref})
        status = 429 if exc.code == "too_many_attempts" else 401
        raise ApiError(status, exc.code, str(exc)) from exc
    sid, _ = create_session(str(res.user_id), str(res.org_id), res.subject, None,
                            {"auth": "local", "pwv": res.password_version})
    with new_session(principal.tenant()) as s:
        record_audit(s, "auth.login", org_id=res.org_id, actor_user_id=res.user_id, ip=_client_ip(request),
                     user_agent=request.headers.get("user-agent"), request_id=getattr(request.state, "request_id", None),
                     details={"method": "local"})
        s.commit()
    resp = JSONResponse({"ok": True, "next": safe_next(body.next), "must_change_password": res.must_change_password})
    _set_cookie(resp, sid)
    return resp


@router.post("/api/v1/auth/change-password", summary="Change your own password (local accounts)")
def change_password(body: PasswordChangeIn, request: Request, principal: Principal = Depends(get_principal)) -> dict:
    if principal.account_type != "local":
        raise ApiError(400, "not_local_account", "Passwords of single sign-on accounts are managed by the identity provider")
    rate_limit(principal, "password_change", 10)
    with plain_session() as s:
        cred = s.get(LocalCredential, principal.user_id)
        ok = cred is not None and verify_password(body.current_password, cred.password_hash)
    if not ok:
        raise ApiError(400, "invalid_current_password", "The current password is not correct")
    problems = password_problems(body.new_password, principal.username or "", principal.email)
    if body.new_password == body.current_password:
        problems.append("Choose a password different from the current one")
    if problems:
        raise ApiError(422, "weak_password", "; ".join(problems), problems)
    version = set_password(principal.user_id, body.new_password, must_change=False)
    if principal.session_id:
        update_session(principal.session_id, pwv=version)  # keep this session; others end
    with new_session(principal.tenant()) as s:
        record_audit(s, "auth.password_change", org_id=principal.org_id, actor_user_id=principal.user_id,
                     ip=_client_ip(request), resource_type="user", resource_id=principal.user_id)
        s.commit()
    return {"ok": True}


# ------------------------------------------------------------------ single sign-on (OIDC)
def _sso_enabled() -> None:
    if not get_settings().auth_sso_enabled:
        raise ApiError(404, "sso_disabled", "Single sign-on is not enabled")


@router.get("/api/v1/auth/login", summary="Start single sign-on (when enabled)")
def login(request: Request, next: str | None = Query(None, max_length=512)) -> RedirectResponse:
    _sso_enabled()
    _login_rate_limit(request)
    return RedirectResponse(begin_login(next), status_code=302)


@router.get("/api/v1/auth/callback", include_in_schema=False)
def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None) -> RedirectResponse:
    if not get_settings().auth_sso_enabled:
        return RedirectResponse("/login?error=sso_disabled", status_code=302)
    if error or not code or not state:
        return RedirectResponse("/login?error=sign_in_cancelled", status_code=302)
    try:
        claims, tokens, next_url = complete_login(code, state)
        user_id, org_id = provision(claims)
        principal = load_principal(user_id, org_id)
    except AuthError as exc:
        with plain_session() as s:
            record_audit(s, "auth.login", org_id=None, outcome="failure", ip=_client_ip(request),
                         request_id=getattr(request.state, "request_id", None), details={"method": "sso", "code": exc.code})
        return RedirectResponse(f"/login?error={exc.code}", status_code=302)
    sid, _ = create_session(str(user_id), str(org_id), claims["sub"], tokens.get("id_token"), {"auth": "sso"})
    with new_session(principal.tenant()) as s:
        record_audit(s, "auth.login", org_id=org_id, actor_user_id=user_id, ip=_client_ip(request),
                     user_agent=request.headers.get("user-agent"), request_id=getattr(request.state, "request_id", None),
                     details={"method": "sso"})
        s.commit()
    resp = RedirectResponse(next_url, status_code=302)
    _set_cookie(resp, sid)
    return resp


# ------------------------------------------------------------------ session
@router.post("/api/v1/auth/logout", summary="Sign out")
def logout(request: Request, principal: Principal = Depends(get_principal)) -> JSONResponse:
    url = logout_url(principal.id_token)
    if principal.session_id:
        destroy_session(principal.session_id)
    with new_session(principal.tenant()) as s:
        record_audit(s, "auth.logout", org_id=principal.org_id, actor_user_id=principal.user_id, ip=_client_ip(request))
        s.commit()
    resp = JSONResponse({"logout_url": url})
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


@router.get("/api/v1/me", summary="Current user, roles, permissions and clearance")
def me(principal: Principal = Depends(get_principal)) -> dict:
    rate_limit(principal, "me", 600)
    return {
        "user": {"id": principal.user_id, "email": principal.email, "display_name": principal.display_name,
                 "subject": principal.subject, "username": principal.username},
        "organization": {"id": principal.org_id, "slug": principal.org_slug, "name": principal.org_name},
        "roles": principal.role_keys,
        "permissions": sorted(principal.permissions),
        "clearance": principal.clearance,
        "auth_method": principal.auth_method,
        "account_type": principal.account_type,
        "must_change_password": principal.must_change_password,
        "csrf_token": principal.csrf_token,
    }
