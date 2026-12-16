#!/usr/bin/env python3
"""Idempotent bootstrap run after migrations (as rag_migrator):
  * the default organization (and, in development, the synthetic second organization used by
    cross-organization tests),
  * registration of the pinned embedding model (key, revision, dimension),
  * a default chunking configuration per organization (heading-aware recursive, 500/80 tokens).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from sqlalchemy import text

from security.passwords import hash_password, password_problems
from shared.config import get_settings
from shared.db import plain_session

MANIFEST = Path(os.getenv("EMBED_MANIFEST", "/app/scripts/models/bge-m3.manifest.json"))
# Synthetic development accounts (mirror the Keycloak development realm). Development only.
DEV_USERS = [
    ("admin.dev", "Dana Admin", "admin@kessor-rag-lab.test", "main", ["platform_admin"], "internal"),
    ("manager.dev", "Mony Manager", "manager@kessor-rag-lab.test", "main", ["knowledge_manager", "knowledge_reviewer"], "confidential"),
    ("reviewer.dev", "Rith Reviewer", "reviewer@kessor-rag-lab.test", "main", ["knowledge_reviewer"], "internal"),
    ("support.dev", "Sokha Support", "support@kessor-rag-lab.test", "main", ["support_engineer"], "internal"),
    ("noc.dev", "Nimol NOC", "noc@kessor-rag-lab.test", "main", ["noc_engineer"], "internal"),
    ("security.dev", "Seyha Security", "security@kessor-rag-lab.test", "main", ["security_engineer"], "restricted"),
    ("auditor.dev", "Ary Auditor", "auditor@kessor-rag-lab.test", "main", ["auditor"], "internal"),
    ("readonly.dev", "Rotha Reader", "readonly@kessor-rag-lab.test", "main", ["read_only_user"], "public"),
    ("outsider.dev", "Oscar Outsider", "outsider@acme.test", "acme-test", ["knowledge_manager", "knowledge_reviewer"], "restricted"),
]


def _secret(name: str) -> str:
    path = os.getenv(f"{name}_FILE")
    if path and Path(path).exists():
        return Path(path).read_text().strip()
    return os.getenv(name, "")


def ensure_local_user(db, username: str, display: str, email: str | None, org_slug: str, roles: list[str],  # noqa: ANN001
                      clearance: str, password: str, must_change: bool) -> str:
    """Create a local account with membership and roles if the username does not exist yet."""
    exists = db.execute(text("SELECT user_id FROM local_credentials WHERE lower(username) = lower(:u)"), {"u": username}).scalar()
    if exists:
        return "exists"
    org_id = db.execute(text("SELECT id FROM organizations WHERE slug = :s"), {"s": org_slug}).scalar()
    if org_id is None:
        return "organization missing"
    user_id = db.execute(text("""INSERT INTO users (oidc_subject, email, display_name) VALUES ('local:' || gen_random_uuid(), :e, :d)
                                 RETURNING id"""), {"e": email, "d": display}).scalar()
    db.execute(text("""INSERT INTO local_credentials (user_id, username, password_hash, must_change_password)
                       VALUES (:id, lower(:u), :h, :m)"""), {"id": user_id, "u": username, "h": hash_password(password), "m": must_change})
    mid = db.execute(text("""INSERT INTO memberships (org_id, user_id, clearance, managed_by_idp) VALUES (:o, :u, :c, false)
                             RETURNING id"""), {"o": org_id, "u": user_id, "c": clearance}).scalar()
    for r in roles:
        db.execute(text("""INSERT INTO membership_roles (membership_id, org_id, role_id)
                           SELECT :m, :o, id FROM roles WHERE key = :r"""), {"m": mid, "o": org_id, "r": r})
    db.execute(text("""INSERT INTO audit_events (org_id, actor_type, action, resource_type, resource_id, details)
                       VALUES (:o, 'system', 'bootstrap.user_create', 'user', :u, CAST(:d AS jsonb))"""),
               {"o": org_id, "u": str(user_id), "d": json.dumps({"username": username, "roles": roles, "clearance": clearance})})
    return "created"


DEFAULT_PARAMS = {"chunk_size": 500, "chunk_overlap": 80, "min_chunk_size": 40, "preserve_headings": True,
                  "preserve_paragraphs": True, "preserve_table_headers": True, "include_document_title": True,
                  "include_section_title": True, "remove_empty": True, "detect_duplicates": True}


def main() -> int:
    s = get_settings()
    orgs = [(s.default_org_slug, s.default_org_name)]
    for item in filter(None, os.getenv("DEV_EXTRA_ORGS", "").split(",")):
        slug, _, name = item.partition(":")
        orgs.append((slug.strip(), (name or slug).strip()))
    manifest = json.loads(MANIFEST.read_text())
    with plain_session() as db:
        for slug, name in orgs:
            db.execute(text("""INSERT INTO organizations (slug, name) VALUES (:s, :n)
                               ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name, updated_at = now()"""), {"s": slug, "n": name})
            org_id = db.execute(text("SELECT id FROM organizations WHERE slug = :s"), {"s": slug}).scalar()
            exists = db.execute(text("SELECT 1 FROM chunking_configurations WHERE org_id = :o AND is_default AND kb_id IS NULL"),
                                {"o": org_id}).scalar()
            if not exists:
                db.execute(text("""INSERT INTO chunking_configurations (org_id, name, description, strategy, params, is_default)
                                   VALUES (:o, 'KESSOR RAG Lab default (heading-aware recursive 500/80)',
                                           'Phase 1 default: heading-aware recursive splitting, 500 tokens, 80 overlap, BGE-M3 tokenizer',
                                           'heading_recursive', CAST(:p AS jsonb), true)"""),
                           {"o": org_id, "p": json.dumps(DEFAULT_PARAMS)})
            print(f"organization ready: {slug}")
        db.execute(text("""
            INSERT INTO embedding_models (key, provider, model_name, revision, dimension, normalization, distance_metric,
                                          max_tokens, pooling, is_active)
            VALUES (:k, 'local', :n, :r, :d, 'l2', 'cosine', :m, :p, true)
            ON CONFLICT (key) DO UPDATE SET revision = EXCLUDED.revision WHERE embedding_models.revision = EXCLUDED.revision
        """), {"k": manifest["model_key"], "n": manifest["repo_id"], "r": manifest["revision"], "d": manifest["dimension"],
               "m": manifest["max_tokens"], "p": manifest["pooling"]})
        registered = db.execute(text("SELECT revision FROM embedding_models WHERE key = :k"), {"k": manifest["model_key"]}).scalar()
        if registered != manifest["revision"]:
            print(f"ERROR: model key {manifest['model_key']} is registered with revision {registered}, manifest pins "
                  f"{manifest['revision']}. Register a new model key and re-embed instead of mixing vector spaces.", file=sys.stderr)
            return 2
        print(f"embedding model registered: {manifest['repo_id']}@{manifest['revision'][:12]} dim={manifest['dimension']}")

        # First administrator (local account). Clearance stays 'internal': administrators get no
        # implicit access to confidential documents (grant clearance with scripts/admin/set_clearance.py).
        admin_user, admin_pw = os.getenv("BOOTSTRAP_ADMIN_USERNAME", "").strip(), _secret("BOOTSTRAP_ADMIN_PASSWORD")
        if admin_user and admin_pw:
            problems = password_problems(admin_pw, admin_user)
            if problems:
                print(f"ERROR: bootstrap admin password rejected: {'; '.join(problems)}", file=sys.stderr)
                return 3
            must_change = os.getenv("BOOTSTRAP_ADMIN_MUST_CHANGE", "true").lower() in ("1", "true", "yes")
            state = ensure_local_user(db, admin_user, "Platform Administrator", None, s.default_org_slug, ["platform_admin"],
                                      "internal", admin_pw, must_change)
            print(f"bootstrap administrator '{admin_user}': {state}")

        dev_pw = os.getenv("DEV_LOCAL_USERS_PASSWORD", "")
        if dev_pw and not s.is_production:
            for username, display, email, org, roles, clearance in DEV_USERS:
                ensure_local_user(db, username, display, email, org, roles, clearance, dev_pw, False)
            print(f"development local accounts ready: {len(DEV_USERS)} synthetic users")
    return 0


if __name__ == "__main__":
    sys.exit(main())
