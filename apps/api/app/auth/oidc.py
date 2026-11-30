"""OpenID Connect: authorization code flow with PKCE (backend-for-frontend) and bearer-token
validation. Tokens never reach browser JavaScript: the browser holds only an opaque,
HttpOnly session cookie whose server-side record lives in Redis (keyed by a SHA-256 hash).

Endpoints default to Keycloak conventions and can be overridden for company SSO
(OIDC_AUTHORIZATION_ENDPOINT, OIDC_TOKEN_ENDPOINT, OIDC_JWKS_URI, OIDC_END_SESSION_ENDPOINT).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from jwt import PyJWKClient

from shared.config import get_settings

from ..redis_client import get_redis

SESSION_COOKIE = "rag_session"
STATE_TTL = 600


class AuthError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Endpoints:
    authorization: str
    token: str
    jwks: str
    end_session: str


@lru_cache
def endpoints() -> Endpoints:
    s = get_settings()
    public, internal = s.oidc_issuer.rstrip("/"), s.oidc_internal_base.rstrip("/")
    return Endpoints(
        authorization=os.getenv("OIDC_AUTHORIZATION_ENDPOINT") or f"{public}/protocol/openid-connect/auth",
        token=os.getenv("OIDC_TOKEN_ENDPOINT") or f"{internal}/protocol/openid-connect/token",
        jwks=os.getenv("OIDC_JWKS_URI") or f"{internal}/protocol/openid-connect/certs",
        end_session=os.getenv("OIDC_END_SESSION_ENDPOINT") or f"{public}/protocol/openid-connect/logout",
    )


@lru_cache
def jwks_client() -> PyJWKClient:
    return PyJWKClient(endpoints().jwks, cache_keys=True, lifespan=600, timeout=5)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def redirect_uri() -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/api/v1/auth/callback"


def safe_next(next_url: str | None) -> str:
    if not next_url or not next_url.startswith("/") or next_url.startswith("//") or "\\" in next_url:
        return "/dashboard"
    return next_url[:512]


def begin_login(next_url: str | None) -> str:
    state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    challenge = _b64(hashlib.sha256(verifier.encode()).digest())
    get_redis().setex(f"oidc:{state}", STATE_TTL, json.dumps({"v": verifier, "n": nonce, "next": safe_next(next_url)}))
    params = {
        "client_id": get_settings().oidc_client_id,
        "response_type": "code",
        "scope": "openid profile email",
        "redirect_uri": redirect_uri(),
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{endpoints().authorization}?{urlencode(params)}"


def complete_login(code: str, state: str) -> tuple[dict[str, Any], dict[str, Any], str]:
    raw = get_redis().getdel(f"oidc:{state}")
    if not raw:
        raise AuthError("invalid_state", "Sign-in request expired or was already used. Start again.")
    st = json.loads(raw)
    s = get_settings()
    resp = httpx.post(
        endpoints().token,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri(),
            "client_id": s.oidc_client_id,
            "client_secret": s.oidc_client_secret,
            "code_verifier": st["v"],
        },
        timeout=10,
    )
    if resp.status_code != 200:
        raise AuthError("token_exchange_failed", "The identity provider rejected the sign-in.")
    tokens = resp.json()
    id_claims = verify_token(tokens["id_token"], audience=s.oidc_client_id, nonce=st["n"])
    access_claims = verify_token(tokens["access_token"], audience=s.oidc_audience)
    return {**access_claims, **{k: id_claims[k] for k in ("email", "name", "preferred_username") if k in id_claims}}, tokens, st["next"]


def verify_token(token: str, audience: str, nonce: str | None = None) -> dict[str, Any]:
    s = get_settings()
    try:
        key = jwks_client().get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256", "PS256", "ES256"],
            audience=audience,
            issuer=s.oidc_issuer,
            leeway=30,
            options={"require": ["exp", "iat", "iss", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthError("invalid_token", f"Token validation failed: {type(exc).__name__}") from exc
    if nonce is not None and claims.get("nonce") != nonce:
        raise AuthError("invalid_token", "Token nonce mismatch")
    azp = claims.get("azp")
    if audience == s.oidc_audience and azp and azp not in s.allowed_azp:
        raise AuthError("invalid_token", "Token was issued to an unknown client")
    return claims


# ------------------------------------------------------------------ sessions
def _key(sid: str) -> str:
    return "sess:" + hashlib.sha256(sid.encode()).hexdigest()


def create_session(user_id: str, org_id: str, subject: str, id_token: str | None,
                   extra: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """extra: {"auth": "local"|"sso", "pwv": <password version for local accounts>}"""
    s = get_settings()
    sid = secrets.token_urlsafe(32)
    now = int(time.time())
    data = {"uid": user_id, "org": org_id, "sub": subject, "csrf": secrets.token_urlsafe(24), "created": now,
            "expires": now + s.session_ttl_s, "idt": id_token, "auth": "sso", **(extra or {})}
    get_redis().setex(_key(sid), min(s.session_idle_s, s.session_ttl_s), json.dumps(data))
    return sid, data


def load_session(sid: str) -> dict[str, Any] | None:
    if not sid or len(sid) > 128:
        return None
    r = get_redis()
    raw = r.get(_key(sid))
    if not raw:
        return None
    data = json.loads(raw)
    now = int(time.time())
    if now >= data["expires"]:
        r.delete(_key(sid))
        return None
    r.expire(_key(sid), min(get_settings().session_idle_s, data["expires"] - now))  # sliding idle timeout
    return data


def update_session(sid: str, **fields: Any) -> None:
    r = get_redis()
    raw = r.get(_key(sid))
    if not raw:
        return
    data = {**json.loads(raw), **fields}
    ttl = r.ttl(_key(sid))
    r.setex(_key(sid), max(ttl, 1), json.dumps(data))


def destroy_session(sid: str) -> dict[str, Any] | None:
    raw = get_redis().getdel(_key(sid))
    return json.loads(raw) if raw else None


def logout_url(id_token: str | None) -> str:
    if not id_token:  # local account: no identity-provider session to end
        return "/login?signed_out=1"
    params = {"post_logout_redirect_uri": f"{get_settings().public_base_url.rstrip('/')}/login",
              "client_id": get_settings().oidc_client_id}
    if id_token:
        params["id_token_hint"] = id_token
    return f"{endpoints().end_session}?{urlencode(params)}"
