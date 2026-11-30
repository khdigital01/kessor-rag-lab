"""Security regression tests against the live stack: authentication, CSRF, RBAC, clearance,
document ACLs and revocation, cross-organization isolation, database RLS, deleted documents."""
from __future__ import annotations

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from support.live import API, Api, app_db, browser_login, set_ctx, sso_enabled, unique

pytestmark = pytest.mark.security

SECRET_DOC = """# Synthetic Confidential Runbook

> SYNTHETIC security test document.

## Core router maintenance window

The quarterly maintenance of core router CR-ZETA-77 happens on the first Sunday. Escalate to the NOC lead.
"""
NOC_DOC = """# Synthetic NOC Escalation Matrix

> SYNTHETIC security test document.

## Escalation for fiber cut FIBER-CUT-ORCHID

Page the NOC on-call engineer and open a carrier ticket within 15 minutes.
"""


@pytest.fixture(scope="module")
def mgr() -> Api:
    return Api("manager.dev")


@pytest.fixture(scope="module")
def kb(mgr: Api) -> dict:
    return mgr.create_kb(unique("sec-kb"), description="security test (synthetic)")


@pytest.fixture(scope="module")
def confidential_doc(mgr: Api, kb: dict) -> dict:
    return mgr.ingest_and_publish(kb["id"], "confidential.md", SECRET_DOC.encode(), title="Synthetic confidential runbook",
                                  classification="confidential")


@pytest.fixture(scope="module")
def noc_doc(mgr: Api, kb: dict) -> dict:
    d = mgr.ingest_and_publish(kb["id"], "noc.md", NOC_DOC.encode(), title="Synthetic NOC matrix", classification="internal")
    r = mgr.put(f"/api/v1/documents/{d['id']}/acl", json=[{"principal_type": "role", "role_key": "noc_engineer"}])
    assert r.status_code == 200, r.text
    return d


def _hits(api: Api, query: str, doc_id: str) -> int:
    total = 0
    for m in ("vector", "keyword", "hybrid"):
        res = api.search(m, query, top_k=20)
        total += sum(1 for r in res["results"] if r["document_id"] == doc_id)
    return total


# ------------------------------------------------------------------ authentication
def test_unauthenticated_requests_rejected():
    c = httpx.Client(base_url=API)
    assert c.get("/api/v1/documents").status_code == 401
    assert c.post("/api/v1/search/hybrid", json={"query": "x"}).status_code == 401
    assert c.get("/api/v1/me", headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401


def test_forged_token_rejected():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    forged = jwt.encode({"sub": "x", "iss": "http://localhost:18080/auth/realms/askbase", "aud": "rag-api",
                         "exp": 4102444800, "iat": 1700000000, "realm_access": {"roles": ["platform_admin"]}},
                        key, algorithm="RS256", headers={"kid": "forged"})
    r = httpx.get(f"{API}/api/v1/me", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


requires_sso = pytest.mark.skipif(not sso_enabled(), reason="single sign-on is disabled (AUTH_SSO_ENABLED=false)")


@requires_sso
def test_browser_session_requires_csrf_token():
    """SSO path (authorization code + PKCE through Keycloak). Local sign-in: test_local_accounts.py."""
    c = browser_login("manager.dev")
    me = c.get("/api/v1/me")
    assert me.status_code == 200 and me.json()["auth_method"] == "session"
    csrf = me.json()["csrf_token"]
    body = {"name": unique("csrf-kb")}
    assert c.post("/api/v1/knowledge-bases", json=body).status_code == 403
    assert c.post("/api/v1/knowledge-bases", json=body, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    ok = c.post("/api/v1/knowledge-bases", json=body, headers={"X-CSRF-Token": csrf})
    assert ok.status_code == 201, ok.text
    flags = c.session_cookie_header.lower()
    assert "httponly" in flags and "samesite=lax" in flags and "path=/" in flags
    out = c.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert out.status_code == 200 and "logout" in out.json()["logout_url"]
    assert c.get("/api/v1/me").status_code == 401  # server-side session destroyed


@requires_sso
def test_open_redirect_blocked():
    r = httpx.get(f"{API}/api/v1/auth/login", params={"next": "//evil.example/steal"}, follow_redirects=False)
    assert r.status_code == 302
    import json
    from urllib.parse import parse_qs, urlsplit

    from app.redis_client import get_redis  # state stored server-side with a safe next URL

    state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
    assert json.loads(get_redis().get(f"oidc:{state}"))["next"] == "/dashboard"


# ------------------------------------------------------------------ RBAC
def test_rbac_read_only_user():
    ro = Api("readonly.dev")
    assert ro.post("/api/v1/knowledge-bases", json={"name": unique("x")}).status_code == 403
    assert ro.post("/api/v1/documents/articles", json={"kb_id": "00000000-0000-0000-0000-000000000000", "title": "x" * 3,
                                                       "body": "synthetic body text"}).status_code == 403
    assert ro.search("keyword", "VPS")["method"] == "keyword"
    assert ro.get("/api/v1/audit-events").status_code == 403
    assert Api("auditor.dev").get("/api/v1/audit-events").status_code == 200


def test_denied_actions_are_audited():
    Api("readonly.dev").post("/api/v1/knowledge-bases", json={"name": unique("y")})
    ev = Api("auditor.dev").get("/api/v1/audit-events", params={"action": "authz.denied"}).json()["items"]
    assert ev and ev[0]["outcome"] == "denied"


# ------------------------------------------------------------------ clearance and classification
def test_platform_admin_without_clearance_cannot_read_confidential(confidential_doc):
    admin = Api("admin.dev")  # platform_admin with internal clearance
    assert admin.get(f"/api/v1/documents/{confidential_doc['id']}").status_code == 404
    assert _hits(admin, "core router CR-ZETA-77 maintenance", confidential_doc["id"]) == 0
    assert _hits(Api("readonly.dev"), "core router CR-ZETA-77 maintenance", confidential_doc["id"]) == 0
    assert _hits(Api("manager.dev"), "core router CR-ZETA-77 maintenance", confidential_doc["id"]) > 0
    assert _hits(Api("security.dev"), "core router CR-ZETA-77 maintenance", confidential_doc["id"]) > 0


def test_cannot_upload_above_own_clearance(kb):
    r = Api("support.dev").upload(kb["id"], "x.md", b"# T\n\nsynthetic restricted text body", classification="restricted")
    assert r.status_code == 400 and r.json()["error"]["code"] == "classification_above_clearance"


def test_chunk_ids_of_hidden_documents_are_not_retrievable(confidential_doc, mgr):
    chunk = mgr.get(f"/api/v1/documents/{confidential_doc['id']}/chunks").json()["chunks"][0]
    assert Api("admin.dev").get(f"/api/v1/chunks/{chunk['id']}").status_code == 404
    assert Api("admin.dev").get(f"/api/v1/chunks/{chunk['id']}/revisions").status_code == 404


# ------------------------------------------------------------------ document ACLs and revocation
def test_document_acl_and_immediate_revocation(noc_doc, mgr):
    q = "fiber cut FIBER-CUT-ORCHID escalation"
    noc, support = Api("noc.dev"), Api("support.dev")
    assert _hits(noc, q, noc_doc["id"]) > 0
    assert _hits(support, q, noc_doc["id"]) == 0
    assert support.get(f"/api/v1/documents/{noc_doc['id']}").status_code == 404
    # Revoke NOC, grant Support: takes effect on the very next query (no cache, enforced by RLS).
    r = mgr.put(f"/api/v1/documents/{noc_doc['id']}/acl", json=[{"principal_type": "role", "role_key": "support_engineer"}])
    assert r.status_code == 200
    assert _hits(noc, q, noc_doc["id"]) == 0
    assert _hits(support, q, noc_doc["id"]) > 0


# ------------------------------------------------------------------ organization isolation
def test_cross_organization_isolation(confidential_doc, noc_doc, kb):
    out = Api("outsider.dev")  # acme-test organization, restricted clearance
    assert out.get(f"/api/v1/knowledge-bases/{kb['id']}").status_code == 404
    assert out.get(f"/api/v1/documents/{noc_doc['id']}").status_code == 404
    own_kbs = {k["id"] for k in out.get("/api/v1/knowledge-bases").json()["items"]}
    assert kb["id"] not in own_kbs
    for q in ("fiber cut FIBER-CUT-ORCHID", "core router CR-ZETA-77", "VPS SSH connection failure"):
        for m in ("vector", "keyword", "hybrid"):
            leaked = [r for r in out.search(m, q, top_k=20)["results"] if r["kb_id"] not in own_kbs]
            assert leaked == [], (m, q)
    # And the other way round.
    acme_kb = out.create_kb(unique("acme-kb"))
    d = out.ingest_and_publish(acme_kb["id"], "acme.md", b"# ACME synthetic\n\n## Widget\n\nThe ACME-WIDGET-424 reset procedure.\n")
    assert Api("manager.dev").get(f"/api/v1/documents/{d['id']}").status_code == 404
    assert not Api("security.dev").search("keyword", "ACME-WIDGET-424", top_k=10)["results"]


def test_database_rls_without_context_returns_nothing():
    with app_db() as conn, conn.cursor() as cur:
        for t in ("documents", "document_chunks", "chunk_revisions", "chunk_embeddings", "knowledge_bases", "audit_events"):
            cur.execute(f"SELECT count(*) FROM {t}")  # noqa: S608 - fixed table names
            assert cur.fetchone()[0] == 0, t


def test_database_rls_blocks_other_org_even_with_max_clearance(noc_doc):
    with app_db() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM organizations WHERE slug = 'acme-test'")
        acme = str(cur.fetchone()[0])
        set_ctx(cur, acme, "", "", 3)
        cur.execute("SELECT count(*) FROM documents WHERE id = %s", (noc_doc["id"],))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT count(*) FROM chunk_embeddings WHERE document_id = %s", (noc_doc["id"],))
        assert cur.fetchone()[0] == 0
        conn.rollback()
        # Writes into another organization are rejected by WITH CHECK.
        set_ctx(cur, acme, "", "", 3)
        with pytest.raises(Exception):
            cur.execute("INSERT INTO knowledge_bases (org_id, name, slug) SELECT id, 'x', 'x' FROM organizations WHERE slug = 'main'")
        conn.rollback()


def test_audit_log_is_append_only():
    with app_db() as conn, conn.cursor() as cur:
        with pytest.raises(Exception):
            cur.execute("DELETE FROM audit_events")
        conn.rollback()
        with pytest.raises(Exception):
            cur.execute("UPDATE audit_events SET action = 'x'")
        conn.rollback()


# ------------------------------------------------------------------ stale embeddings and deletion
def test_stale_embedding_is_never_served(mgr, kb):
    d = mgr.ingest_and_publish(kb["id"], "stale.md", b"# Stale synthetic\n\n## Topic\n\nThe STALE-CHECK-5150 procedure restarts the cache.\n")
    q = "STALE-CHECK-5150 cache restart"
    assert _hits(mgr, q, d["id"]) > 0
    me = mgr.get("/api/v1/me").json()
    with app_db() as conn, conn.cursor() as cur:
        role_ids = ""
        set_ctx(cur, me["organization"]["id"], me["user"]["id"], role_ids, 2)
        cur.execute("""UPDATE chunk_revisions r SET content_checksum = 'tampered' FROM document_chunks c
                       WHERE c.published_revision_id = r.id AND c.document_id = %s""", (d["id"],))
        assert cur.rowcount > 0
        conn.commit()
    try:
        vec = mgr.search("vector", q, top_k=20)["results"]
        assert not [r for r in vec if r["document_id"] == d["id"]], "vector served for content with a different checksum"
    finally:
        mgr.delete(f"/api/v1/documents/{d['id']}")


def test_deleted_document_is_not_retrievable(mgr, kb):
    d = mgr.ingest_and_publish(kb["id"], "gone.md", b"# Gone synthetic\n\n## Topic\n\nThe DELETE-ME-8080 procedure is obsolete.\n")
    chunk = mgr.get(f"/api/v1/documents/{d['id']}/chunks").json()["chunks"][0]
    assert mgr.delete(f"/api/v1/documents/{d['id']}").status_code == 200
    assert _hits(mgr, "DELETE-ME-8080 obsolete procedure", d["id"]) == 0
    for path in (f"/api/v1/documents/{d['id']}", f"/api/v1/documents/{d['id']}/extracted-text",
                 f"/api/v1/documents/{d['id']}/chunks", f"/api/v1/documents/{d['id']}/original", f"/api/v1/chunks/{chunk['id']}"):
        assert mgr.get(path).status_code == 404, path
