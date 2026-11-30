"""User provisioning from OIDC claims and loading of the per-request principal.

Authorization data (roles, clearance) lives in the application database. On first sign-in the
user is provisioned from the token's realm roles and groups; with AUTH_SYNC_ROLES_FROM_IDP=true
(development default) roles and clearance are re-synchronized at every sign-in for memberships
managed by the identity provider.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select, text

from shared.config import get_settings
from shared.constants import CLASSIFICATION_LEVEL, CLASSIFICATIONS, ROLES
from shared.db import TenantContext, plain_session
from shared.models import Membership, MembershipRole, Organization, Role, User, utcnow

from ..redis_client import get_redis
from .oidc import AuthError


@dataclass
class Principal:
    user_id: uuid.UUID
    org_id: uuid.UUID
    org_slug: str
    org_name: str
    subject: str
    email: str | None
    display_name: str | None
    clearance: str
    role_keys: list[str] = field(default_factory=list)
    role_ids: list[uuid.UUID] = field(default_factory=list)
    permissions: set[str] = field(default_factory=set)
    auth_method: str = "session"
    session_id: str | None = None
    csrf_token: str | None = None
    id_token: str | None = None
    username: str | None = None          # local accounts only
    account_type: str = "sso"            # "local" or "sso"
    must_change_password: bool = False
    password_version: str | None = None

    @property
    def clearance_level(self) -> int:
        return CLASSIFICATION_LEVEL.get(self.clearance, -1)

    def tenant(self) -> TenantContext:
        return TenantContext(org_id=self.org_id, user_id=self.user_id, role_ids=tuple(self.role_ids),
                             clearance=self.clearance_level)

    def has(self, perm: str) -> bool:
        return perm in self.permissions


def _set_ctx(s, user_id: uuid.UUID | None, org_id: uuid.UUID | None) -> None:  # noqa: ANN001
    s.execute(text("SELECT set_config('app.user_id', :u, true), set_config('app.org_id', :o, true)"),
              {"u": str(user_id) if user_id else "", "o": str(org_id) if org_id else ""})


def _claims_org(claims: dict[str, Any]) -> str:
    for g in claims.get("groups", []) or []:
        parts = [p for p in str(g).split("/") if p]
        if len(parts) == 2 and parts[0] == "orgs":
            return parts[1]
    return get_settings().default_org_slug


def _claims_roles(claims: dict[str, Any]) -> tuple[list[str], str]:
    realm_roles = (claims.get("realm_access") or {}).get("roles", []) or []
    roles = sorted({r for r in realm_roles if r in ROLES})
    clearance = "internal"
    for c in CLASSIFICATIONS:
        if f"clearance_{c}" in realm_roles and CLASSIFICATION_LEVEL[c] > CLASSIFICATION_LEVEL[clearance]:
            clearance = c
    if "clearance_public" in realm_roles and not any(f"clearance_{c}" in realm_roles for c in CLASSIFICATIONS[1:]):
        clearance = "public"
    return roles, clearance


def provision(claims: dict[str, Any]) -> tuple[uuid.UUID, uuid.UUID]:
    """Create or update the user and membership for the token's subject. Returns (user_id, org_id)."""
    sub = claims["sub"]
    cache_key = f"prov:{sub}"
    cached = get_redis().get(cache_key)
    if cached and claims.get("_from_bearer"):
        d = json.loads(cached)
        return uuid.UUID(d["u"]), uuid.UUID(d["o"])
    settings = get_settings()
    org_slug = _claims_org(claims)
    idp_roles, idp_clearance = _claims_roles(claims)
    with plain_session() as s:
        user = s.scalar(select(User).where(User.oidc_subject == sub))
        email = claims.get("email")
        name = claims.get("name") or claims.get("preferred_username")
        if user is None:
            user = User(oidc_subject=sub, email=email, display_name=name)
            s.add(user)
            s.flush()
        elif not user.is_active:
            raise AuthError("user_disabled", "This account is disabled")
        else:
            user.email, user.display_name = email or user.email, name or user.display_name
        user.last_login_at = utcnow()
        org = s.scalar(select(Organization).where(Organization.slug == org_slug))
        if org is None:
            raise AuthError("organization_not_provisioned", f"Organization '{org_slug}' is not provisioned")
        _set_ctx(s, user.id, org.id)
        m = s.scalar(select(Membership).where(Membership.org_id == org.id, Membership.user_id == user.id))
        role_rows = {r.key: r for r in s.scalars(select(Role)).all()}
        if m is None:
            m = Membership(org_id=org.id, user_id=user.id, clearance=idp_clearance, managed_by_idp=True)
            s.add(m)
            s.flush()
            for key in idp_roles or ["read_only_user"]:
                s.add(MembershipRole(membership_id=m.id, org_id=org.id, role_id=role_rows[key].id))
        elif settings.auth_sync_roles_from_idp and m.managed_by_idp:
            m.clearance = idp_clearance
            existing = set(s.scalars(select(MembershipRole.role_id).where(MembershipRole.membership_id == m.id)).all())
            wanted = {role_rows[k].id for k in (idp_roles or ["read_only_user"])}
            for rid in existing - wanted:
                s.query(MembershipRole).filter(MembershipRole.membership_id == m.id, MembershipRole.role_id == rid).delete()
            for rid in wanted - existing:
                s.add(MembershipRole(membership_id=m.id, org_id=org.id, role_id=rid))
        if not m.is_active:
            raise AuthError("membership_disabled", "Your access to this organization is disabled")
        uid, oid = user.id, org.id
    get_redis().setex(cache_key, 300, json.dumps({"u": str(uid), "o": str(oid)}))
    return uid, oid


def load_principal(user_id: uuid.UUID, org_id: uuid.UUID) -> Principal:
    with plain_session() as s:
        _set_ctx(s, user_id, org_id)
        row = s.execute(
            text("""
              SELECT u.oidc_subject, u.email, u.display_name, u.is_active, m.clearance, m.is_active AS m_active,
                     o.slug, o.name, lc.username, lc.must_change_password, lc.password_changed_at,
                     COALESCE(array_agg(DISTINCT r.key) FILTER (WHERE r.key IS NOT NULL), '{}') AS role_keys,
                     COALESCE(array_agg(DISTINCT r.id) FILTER (WHERE r.id IS NOT NULL), '{}') AS role_ids,
                     COALESCE((SELECT array_agg(DISTINCT p.key) FROM membership_roles mr2
                               JOIN role_permissions rp ON rp.role_id = mr2.role_id
                               JOIN permissions p ON p.id = rp.permission_id
                               WHERE mr2.membership_id = m.id), '{}') AS perms
              FROM users u
              JOIN memberships m ON m.user_id = u.id AND m.org_id = :org
              JOIN organizations o ON o.id = m.org_id
              LEFT JOIN membership_roles mr ON mr.membership_id = m.id
              LEFT JOIN roles r ON r.id = mr.role_id
              LEFT JOIN local_credentials lc ON lc.user_id = u.id
              WHERE u.id = :uid
              GROUP BY u.id, m.id, o.id, lc.user_id
            """),
            {"uid": user_id, "org": org_id},
        ).first()
    if row is None or not row.is_active or not row.m_active:
        raise AuthError("no_membership", "No active membership for this organization")
    return Principal(
        user_id=user_id, org_id=org_id, org_slug=row.slug, org_name=row.name, subject=row.oidc_subject,
        email=row.email, display_name=row.display_name, clearance=row.clearance,
        role_keys=sorted(row.role_keys), role_ids=list(row.role_ids), permissions=set(row.perms),
        username=row.username, account_type="local" if row.username else "sso",
        must_change_password=bool(row.must_change_password),
        password_version=str(row.password_changed_at.timestamp()) if row.password_changed_at else None,
    )
