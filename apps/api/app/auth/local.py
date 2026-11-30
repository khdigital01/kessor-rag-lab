"""Local username/password sign-in.

* Unknown usernames and wrong passwords get the same error and similar timing (a dummy hash is
  verified when the user does not exist), so usernames cannot be discovered.
* After LOGIN_MAX_FAILURES failed attempts for a username (counted in Redis whether or not the
  account exists) sign-in is refused for LOGIN_LOCKOUT_S seconds.
* The session records a password version; changing or resetting the password ends every
  existing session of that account.
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select, text

from security.passwords import DUMMY_HASH, hash_password, needs_rehash, verify_password
from shared.config import get_settings
from shared.db import plain_session
from shared.models import LocalCredential, Membership, Organization, User, utcnow

from ..redis_client import get_redis
from .oidc import AuthError


@dataclass
class LocalLoginResult:
    user_id: uuid.UUID
    org_id: uuid.UUID
    subject: str
    password_version: str
    must_change_password: bool


def password_version(changed_at) -> str:  # noqa: ANN001
    return str(changed_at.timestamp())


def _fail_key(username: str) -> str:
    return "loginfail:" + hashlib.sha256(username.lower().encode()).hexdigest()


def locked_out(username: str) -> bool:
    n = get_redis().get(_fail_key(username))
    return bool(n) and int(n) >= get_settings().login_max_failures


def _record_failure(username: str) -> None:
    r = get_redis()
    key = _fail_key(username)
    n = r.incr(key)
    if n == 1 or n >= get_settings().login_max_failures:
        r.expire(key, get_settings().login_lockout_s)


def authenticate(username: str, password: str) -> LocalLoginResult:
    username = username.strip().lower()
    if locked_out(username):
        raise AuthError("too_many_attempts", "Too many failed sign-in attempts. Try again later.")
    with plain_session() as s:
        cred = s.scalar(select(LocalCredential).where(func.lower(LocalCredential.username) == username))
        ok = verify_password(password, cred.password_hash if cred else DUMMY_HASH)
        if cred is None or not ok:
            _record_failure(username)
            raise AuthError("invalid_credentials", "Invalid username or password")
        user = s.get(User, cred.user_id)
        if user is None or not user.is_active:
            raise AuthError("user_disabled", "This account is disabled")
        s.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user.id)})
        default_slug = get_settings().default_org_slug
        rows = s.execute(select(Membership.org_id, Membership.is_active, Organization.slug)
                         .join(Organization, Organization.id == Membership.org_id)
                         .where(Membership.user_id == user.id)).all()
        active = [r for r in rows if r.is_active]
        if not active:
            raise AuthError("membership_disabled", "This account has no active organization membership")
        org_id = next((r.org_id for r in active if r.slug == default_slug), active[0].org_id)
        if needs_rehash(cred.password_hash):
            cred.password_hash = hash_password(password)
        cred.last_login_at = user.last_login_at = utcnow()
        result = LocalLoginResult(user_id=user.id, org_id=org_id, subject=user.oidc_subject,
                                  password_version=password_version(cred.password_changed_at),
                                  must_change_password=cred.must_change_password)
    get_redis().delete(_fail_key(username))
    return result


def set_password(user_id: uuid.UUID, new_password: str, must_change: bool) -> str:
    """Store a new password; returns the new password version (ends other sessions)."""
    with plain_session() as s:
        cred = s.get(LocalCredential, user_id)
        if cred is None:
            raise AuthError("not_local_account", "This account does not use a local password")
        now = utcnow()
        cred.password_hash = hash_password(new_password)
        cred.must_change_password = must_change
        cred.password_changed_at, cred.updated_at = now, now
        return password_version(now)
