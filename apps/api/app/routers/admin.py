"""Administration: users, roles, clearance, security posture and system information."""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, text

from security.clamav import ClamdClient
from security.passwords import generate_temporary_password, hash_password, password_problems
from shared.config import get_settings
from shared.constants import CLASSIFICATION_LEVEL, CLEARANCE_MANAGER_ROLES
from shared.embeddings_client import get_embedding_client
from shared.models import (
    LocalCredential,
    Membership,
    MembershipRole,
    Permission,
    Role,
    RolePermission,
    SystemSetting,
    User,
    utcnow,
)

from ..common import iso
from ..deps import RequestCtx, require, require_any
from ..errors import bad_request, forbidden, not_found
from ..redis_client import get_broker_redis
from .system import health_checks

router = APIRouter(prefix="/api/v1/admin", tags=["administration"])


class UserUpdate(BaseModel):
    roles: list[str] | None = Field(None, max_length=10)
    is_active: bool | None = None
    managed_by_idp: bool | None = None


class ClearanceUpdate(BaseModel):
    clearance: Literal["public", "internal", "confidential", "restricted"]
    reason: str = Field(min_length=5, max_length=500)


def _members(ctx: RequestCtx, user_id: uuid.UUID | None = None) -> list[dict]:
    stmt = (select(Membership, User, LocalCredential.username, LocalCredential.must_change_password)
            .join(User, User.id == Membership.user_id)
            .outerjoin(LocalCredential, LocalCredential.user_id == User.id)
            .where(Membership.org_id == ctx.org_id))
    if user_id:
        stmt = stmt.where(User.id == user_id)
    rows = ctx.db.execute(stmt.order_by(User.email)).all()
    roles = ctx.db.execute(select(MembershipRole.membership_id, Role.key).join(Role, Role.id == MembershipRole.role_id)).all()
    by_m: dict[uuid.UUID, list[str]] = {}
    for mid, key in roles:
        by_m.setdefault(mid, []).append(key)
    return [{"user_id": u.id, "email": u.email, "display_name": u.display_name, "roles": sorted(by_m.get(m.id, [])),
             "clearance": m.clearance, "is_active": m.is_active and u.is_active, "managed_by_idp": m.managed_by_idp,
             "account_type": "local" if uname else "sso", "username": uname, "must_change_password": bool(mcp),
             "last_login_at": iso(u.last_login_at), "created_at": iso(m.created_at)} for m, u, uname, mcp in rows]


@router.get("/users", summary="Organization members")
def users(ctx: RequestCtx = Depends(require_any("system.configure", "audit.read"))) -> list[dict]:
    return _members(ctx)


@router.patch("/users/{user_id}", summary="Update roles or status (roles managed by the IdP are re-synced at sign-in)")
def update_user(user_id: uuid.UUID, body: UserUpdate, ctx: RequestCtx = Depends(require("system.configure"))) -> dict:
    m = ctx.db.scalar(select(Membership).where(Membership.org_id == ctx.org_id, Membership.user_id == user_id))
    if m is None:
        raise not_found("User")
    if user_id == ctx.user_id and body.is_active is False:
        raise bad_request("self_lockout", "You cannot deactivate yourself")
    if body.roles is not None:
        known = {r.key: r.id for r in ctx.db.scalars(select(Role)).all()}
        unknown = [r for r in body.roles if r not in known]
        if unknown:
            raise bad_request("unknown_role", f"Unknown roles: {', '.join(unknown)}")
        if user_id == ctx.user_id and "platform_admin" not in body.roles:
            raise bad_request("self_lockout", "You cannot remove your own Platform Administrator role")
        ctx.db.execute(delete(MembershipRole).where(MembershipRole.membership_id == m.id))
        for r in body.roles:
            ctx.db.add(MembershipRole(membership_id=m.id, org_id=ctx.org_id, role_id=known[r]))
        m.managed_by_idp = False if body.managed_by_idp is None else body.managed_by_idp
    if body.is_active is not None:
        m.is_active = body.is_active
    if body.managed_by_idp is not None:
        m.managed_by_idp = body.managed_by_idp
    m.updated_at = utcnow()
    ctx.audit("admin.user_update", "user", user_id, details=body.model_dump(exclude_none=True))
    ctx.db.commit()
    return _members(ctx, user_id)[0]


class LocalUserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$")
    display_name: str = Field(min_length=1, max_length=120)
    email: str | None = Field(None, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    roles: list[str] = Field(default_factory=lambda: ["read_only_user"], min_length=1, max_length=10)
    clearance: Literal["public", "internal", "confidential", "restricted"] = "internal"
    password: str | None = Field(None, max_length=256, description="Leave empty to generate a temporary password")
    must_change_password: bool = True


class PasswordReset(BaseModel):
    password: str | None = Field(None, max_length=256, description="Leave empty to generate a temporary password")
    must_change_password: bool = True


def _check_password(password: str, username: str, email: str | None) -> None:
    problems = password_problems(password, username, email)
    if problems:
        raise bad_request("weak_password", "; ".join(problems), problems)


@router.post("/users", status_code=201, summary="Create a local user account in this organization")
def create_local_user(body: LocalUserCreate, ctx: RequestCtx = Depends(require("system.configure"))) -> dict:
    username = body.username.lower()
    if CLASSIFICATION_LEVEL[body.clearance] > ctx.principal.clearance_level:
        raise forbidden("You cannot grant clearance above your own")
    known = {r.key: r.id for r in ctx.db.scalars(select(Role)).all()}
    unknown = [r for r in body.roles if r not in known]
    if unknown:
        raise bad_request("unknown_role", f"Unknown roles: {', '.join(unknown)}")
    if ctx.db.scalar(select(LocalCredential.user_id).where(func.lower(LocalCredential.username) == username)):
        raise bad_request("username_taken", "This username is already in use")
    temporary = body.password is None
    password = body.password or generate_temporary_password()
    if not temporary:
        _check_password(password, username, body.email)
    user = User(oidc_subject=f"local:{uuid.uuid4()}", email=body.email, display_name=body.display_name)
    ctx.db.add(user)
    ctx.db.flush()
    ctx.db.add(LocalCredential(user_id=user.id, username=username, password_hash=hash_password(password),
                               must_change_password=body.must_change_password or temporary))
    m = Membership(org_id=ctx.org_id, user_id=user.id, clearance=body.clearance, managed_by_idp=False)
    ctx.db.add(m)
    ctx.db.flush()
    for r in body.roles:
        ctx.db.add(MembershipRole(membership_id=m.id, org_id=ctx.org_id, role_id=known[r]))
    ctx.audit("admin.user_create", "user", user.id, details={"username": username, "roles": body.roles, "clearance": body.clearance})
    ctx.db.commit()
    out = _members(ctx, user.id)[0]
    if temporary:
        out["temporary_password"] = password  # shown once; never stored in clear text
    return out


@router.post("/users/{user_id}/reset-password", summary="Reset a local account's password (ends its sessions)")
def reset_password(user_id: uuid.UUID, body: PasswordReset, ctx: RequestCtx = Depends(require("system.configure"))) -> dict:
    if user_id == ctx.user_id:
        raise bad_request("use_change_password", "Use Change password for your own account")
    m = ctx.db.scalar(select(Membership).where(Membership.org_id == ctx.org_id, Membership.user_id == user_id))
    cred = ctx.db.get(LocalCredential, user_id)
    if m is None or cred is None:
        raise not_found("Local user")
    temporary = body.password is None
    password = body.password or generate_temporary_password()
    if not temporary:
        user = ctx.db.get(User, user_id)
        _check_password(password, cred.username, user.email if user else None)
    now = utcnow()
    cred.password_hash = hash_password(password)
    cred.must_change_password = body.must_change_password or temporary
    cred.password_changed_at, cred.updated_at = now, now
    ctx.audit("admin.password_reset", "user", user_id)
    ctx.db.commit()
    out = _members(ctx, user_id)[0]
    if temporary:
        out["temporary_password"] = password
    return out


@router.put("/users/{user_id}/clearance", summary="Change a user's clearance (security officers; never your own)")
def set_clearance(user_id: uuid.UUID, body: ClearanceUpdate, ctx: RequestCtx = Depends(require_any("system.configure", "audit.read"))) -> dict:
    if not CLEARANCE_MANAGER_ROLES & set(ctx.principal.role_keys):
        raise forbidden("Only Security Engineers or Platform Administrators can change clearance")
    if user_id == ctx.user_id:
        raise forbidden("You cannot change your own clearance")
    if CLASSIFICATION_LEVEL[body.clearance] > ctx.principal.clearance_level:
        raise forbidden("You cannot grant clearance above your own")
    m = ctx.db.scalar(select(Membership).where(Membership.org_id == ctx.org_id, Membership.user_id == user_id))
    if m is None:
        raise not_found("User")
    previous = m.clearance
    m.clearance, m.managed_by_idp, m.updated_at = body.clearance, False, utcnow()
    ctx.audit("admin.clearance_change", "user", user_id, details={"from": previous, "to": body.clearance, "reason": body.reason})
    ctx.db.commit()
    return _members(ctx, user_id)[0]


@router.get("/roles", summary="Roles and their permissions")
def roles(ctx: RequestCtx = Depends(require("knowledge.read"))) -> dict:
    rows = ctx.db.execute(select(Role.key, Role.name, Role.description, Permission.key)
                          .outerjoin(RolePermission, RolePermission.role_id == Role.id)
                          .outerjoin(Permission, Permission.id == RolePermission.permission_id)).all()
    out: dict[str, dict] = {}
    for key, name, desc, perm in rows:
        out.setdefault(key, {"key": key, "name": name, "description": desc, "permissions": []})
        if perm:
            out[key]["permissions"].append(perm)
    perms = ctx.db.execute(select(Permission.key, Permission.description).order_by(Permission.key)).all()
    return {"roles": sorted(out.values(), key=lambda r: r["name"]),
            "permissions": [{"key": k, "description": d} for k, d in perms],
            "clearance_levels": list(CLASSIFICATION_LEVEL),
            "note": "Clearance is separate from roles. Platform Administrators do not automatically see confidential documents."}


@router.get("/security", summary="Security posture")
def security(ctx: RequestCtx = Depends(require_any("system.configure", "audit.read"))) -> dict:
    s = get_settings()
    rls = ctx.db.execute(text("""
        SELECT c.relname, c.relrowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind = 'r' ORDER BY c.relname""")).all()
    roles = ctx.db.execute(text("SELECT rolname, rolbypassrls, rolsuper FROM pg_roles WHERE rolname IN ('rag_app','rag_worker','rag_migrator')")).all()
    try:
        clam = ClamdClient(s.clamav_host, s.clamav_port, 5)
        clamav = {"reachable": clam.ping(), "version": clam.version()}
    except Exception as exc:  # noqa: BLE001
        clamav = {"reachable": False, "error": type(exc).__name__}
    return {
        "row_level_security": {"tables": [{"table": n, "enabled": e} for n, e in rls],
                               "tables_without_rls": [n for n, e in rls if not e and n not in
                                                      ("alembic_version", "organizations", "users", "roles", "permissions",
                                                       "role_permissions", "embedding_models")]},
        "database_roles": [{"role": r, "bypass_rls": b, "superuser": su} for r, b, su in roles],
        "malware_scanning": {"required": s.malware_scan_required, **clamav},
        "uploads": {"max_mb": s.max_upload_mb, "allowed_types": [".pdf", ".docx", ".xlsx", ".txt", ".md", ".html", ".csv", ".json"],
                    "max_zip_uncompressed_mb": s.max_zip_uncompressed_mb, "max_zip_ratio": s.max_zip_ratio},
        "parsing": {"sandbox": "subprocess with CPU/memory/file limits", "memory_mb": s.parser_memory_mb,
                    "timeout_s": s.parser_timeout_s, "ocr": s.ocr_enabled, "ocr_languages": s.ocr_languages},
        "connectors": {"allowed_hosts": [h for h in s.connector_allowed_hosts.split(",") if h],
                       "allow_private_networks": s.connector_allow_private_networks},
        "sessions": {"cookie_secure": s.cookie_secure, "ttl_s": s.session_ttl_s, "idle_s": s.session_idle_s},
        "external_ai_apis": ("enabled: approved, redacted PUBLIC content may be sent to "
                             f"{s.external_llm_base_url} ({s.external_llm_model or 'model not set'})"
                             if s.llm_enabled and s.allow_external_llm else "none (ALLOW_EXTERNAL_LLM=false)"),
        "llm": (f"enabled, default mode {s.llm_mode}" + (f"; local model {s.local_llm_model}" if s.local_llm_model else "")
                if s.llm_enabled else "disabled (LLM_ENABLED=false): retrieval only"),
        "retention": {"document_purge_after_days": s.document_purge_after_days, "search_log_days": s.search_log_retention_days,
                      "audit_days": s.audit_retention_days},
    }


SBOM_FORMATS = {"cyclonedx": "cdx.json", "spdx": "spdx.json", "syft": "syft.json"}
SUPPLY_CHAIN_REFRESH = "make sbom vuln-scan secrets-scan sast security-report"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


@router.get("/supply-chain", summary="Software supply chain: SBOMs, vulnerability, secret and SAST scans, model inventory")
def supply_chain(ctx: RequestCtx = Depends(require_any("system.configure", "audit.read"))) -> dict:
    """Read-only view of the files written by the release tooling. Nothing is scanned here: the numbers are those of the
    last `make security-report` run, and its date is returned so the page can show how fresh they are."""
    root = Path(get_settings().security_dir)
    summary = _read_json(root / "vulnerability-reports" / "summary.json")
    inventory = _read_json(root / "model-inventory.json") or {}
    generative = inventory.get("generative_models")
    return {
        "available": summary is not None,
        "refresh_command": SUPPLY_CHAIN_REFRESH,
        "summary": summary,
        "model_inventory": [m for m in [*inventory.get("models", []), *(generative if isinstance(generative, list) else [])]
                            if isinstance(m, dict)],
        "generative_models_note": generative if isinstance(generative, str) else None,
    }


@router.get("/supply-chain/sbom/{name}/{fmt}", summary="Download an SBOM (CycloneDX, SPDX or Syft JSON)")
def download_sbom(name: str, fmt: Literal["cyclonedx", "spdx", "syft"],
                  ctx: RequestCtx = Depends(require_any("system.configure", "audit.read"))) -> FileResponse:
    sbom_dir = Path(get_settings().security_dir) / "sbom"
    known = {p.name.removesuffix(".syft.json") for p in sbom_dir.glob("*.syft.json")}
    if name not in known:  # only names produced by `make sbom`; never a caller-supplied path
        raise not_found("SBOM")
    path = sbom_dir / f"{name}.{SBOM_FORMATS[fmt]}"
    if not path.is_file():
        raise not_found("SBOM format")
    return FileResponse(path, media_type="application/json", filename=f"kessor-rag-lab-{name}.{SBOM_FORMATS[fmt]}")


@router.get("/system", summary="System information")
def system_info(ctx: RequestCtx = Depends(require("system.configure"))) -> dict:
    s = get_settings()
    db = ctx.db.execute(text("""SELECT version() AS pg, (SELECT extversion FROM pg_extension WHERE extname='vector') AS vector,
                                pg_size_pretty(pg_database_size(current_database())) AS db_size,
                                pg_size_pretty(pg_total_relation_size('chunk_embeddings')) AS vectors_size,
                                pg_database_size(current_database()) AS db_bytes,
                                pg_total_relation_size('chunk_embeddings') AS embeddings_total_bytes,
                                pg_relation_size('chunk_embeddings_hnsw_cosine') AS hnsw_index_bytes,
                                pg_relation_size('chunk_revisions_tsv') AS fts_index_bytes,
                                pg_relation_size('chunk_revisions_identifiers') AS identifier_index_bytes,
                                (SELECT count(*) FROM chunk_embeddings) AS vector_rows""")).one()
    try:
        model = get_embedding_client().models()
    except Exception:  # noqa: BLE001
        model = None
    return {
        "environment": s.environment, "public_base_url": s.public_base_url,
        "postgres": db.pg.split(",")[0], "pgvector": db.vector, "database_size": db.db_size, "vector_index_size": db.vectors_size,
        "storage": {
            "measured": {"database_bytes": db.db_bytes, "chunk_embeddings_total_bytes": db.embeddings_total_bytes,
                         "hnsw_index_bytes": db.hnsw_index_bytes, "fts_gin_index_bytes": db.fts_index_bytes,
                         "identifier_gin_index_bytes": db.identifier_index_bytes},
            "vector_rows_in_this_organization": db.vector_rows,
            "estimated_raw_vector_bytes": db.vector_rows * 1024 * 4,
            "note": "Measured sizes cover the whole database (all organizations, including old revisions). "
                    "The raw estimate is 1,024 x 4 bytes per vector visible to you.",
        },
        "embedding_model": model, "queues": {q: get_broker_redis().llen(q) for q in ("ingest", "embed", "maintenance")},
        "search_defaults": {"vector_candidates": s.search_vector_candidates, "keyword_candidates": s.search_keyword_candidates,
                            "final_k": s.search_final_k, "rrf_k": s.search_rrf_k, "hnsw_ef_search": s.hnsw_ef_search},
        "health": health_checks(),
    }


class SettingIn(BaseModel):
    value: dict = Field(default_factory=dict)


SETTING_KEYS = {"retrieval_defaults", "chunking_defaults", "retention", "ui", "connectors"}


@router.get("/settings", summary="Organization settings")
def get_settings_(ctx: RequestCtx = Depends(require("system.configure"))) -> list[dict]:
    rows = ctx.db.scalars(select(SystemSetting).order_by(SystemSetting.key)).all()
    return [{"key": r.key, "scope": "organization" if r.org_id else "global", "value": r.value,
             "updated_at": iso(r.updated_at)} for r in rows]


@router.put("/settings/{key}", summary="Set an organization setting")
def put_setting(key: str, body: SettingIn, ctx: RequestCtx = Depends(require("system.configure"))) -> dict:
    if key not in SETTING_KEYS:
        raise bad_request("unknown_setting", f"Allowed keys: {', '.join(sorted(SETTING_KEYS))}")
    row = ctx.db.scalar(select(SystemSetting).where(SystemSetting.org_id == ctx.org_id, SystemSetting.key == key))
    if row is None:
        row = SystemSetting(org_id=ctx.org_id, key=key)
        ctx.db.add(row)
    row.value, row.updated_by, row.updated_at = body.value, ctx.user_id, utcnow()
    ctx.audit("admin.setting_update", "system_setting", key)
    ctx.db.commit()
    return {"key": key, "value": row.value}
