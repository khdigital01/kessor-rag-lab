"""Integration: upload -> scan -> extract -> chunk -> review -> embed -> publish -> search,
chunk editing with revisions, version activation and deletion, against the live stack."""
from __future__ import annotations

import time

import pytest
from support.live import Api, app_db, set_ctx, unique

pytestmark = pytest.mark.integration

ARTICLE = """# Synthetic Load Balancer Guide

> SYNTHETIC test document.

## Health check failures

If backends are marked unhealthy, confirm the health check path returns HTTP 200 and that the
security group allows the load balancer subnet on the backend port.

## Sticky sessions

Enable cookie-based stickiness when the application keeps session state in memory.

## TLS certificates

Upload the certificate chain in PEM format. Error LB-TLS-0007 means the chain is incomplete.
"""

V2 = ARTICLE.replace("Error LB-TLS-0007 means the chain is incomplete.",
                     "Error LB-TLS-0099 means the private key does not match the certificate.")


@pytest.fixture(scope="module")
def mgr() -> Api:
    return Api("manager.dev")


@pytest.fixture(scope="module")
def kb(mgr: Api) -> dict:
    return mgr.create_kb(unique("it-kb"), description="integration test (synthetic)")


def test_upload_extract_and_review_required(mgr: Api, kb: dict):
    r = mgr.upload(kb["id"], "lb-guide.md", ARTICLE.encode(), title="Synthetic LB guide")
    assert r.status_code == 202, r.text
    doc = mgr.wait_status(str(r.json()["document"]["id"]))
    assert doc["status"] == "review_required"
    text = mgr.get(f"/api/v1/documents/{doc['id']}/extracted-text").json()
    assert "Sticky sessions" in [s["heading"] for s in text["sections"]]
    assert text["token_count"] > 50 and text["language"] == "en"
    v = mgr.get(f"/api/v1/documents/{doc['id']}/versions").json()[0]
    assert v["scan_result"]["clean"] is True and v["scan_result"]["engine"] == "clamav"


def _doc(mgr: Api, kb: dict, title: str = "Synthetic LB guide") -> dict:
    items = mgr.get("/api/v1/documents", params={"kb_id": kb["id"]}).json()["items"]
    return next(d for d in items if d["title"] == title)


def test_preview_does_not_write(mgr: Api, kb: dict):
    doc = _doc(mgr, kb)
    before = mgr.get(f"/api/v1/documents/{doc['id']}/chunk-sets").json()
    r = mgr.post(f"/api/v1/documents/{doc['id']}/chunk-preview",
                 json={"configs": [{"strategy": "heading_recursive", "chunk_size": 500, "chunk_overlap": 80},
                                   {"strategy": "recursive", "chunk_size": 25, "chunk_overlap": 5, "min_chunk_size": 0}]})
    assert r.status_code == 200, r.text
    p = r.json()["previews"]
    assert len(p) == 2 and p[1]["stats"]["total_chunks"] > p[0]["stats"]["total_chunks"]
    assert p[1]["stats"]["max_tokens"] <= 25 and p[0]["stats"]["strategy"] == "heading_recursive"
    assert mgr.get(f"/api/v1/documents/{doc['id']}/chunk-sets").json() == before
    bad = mgr.post(f"/api/v1/documents/{doc['id']}/chunk-preview", json={"config": {"chunk_size": 100, "chunk_overlap": 150}})
    assert bad.status_code == 422


def test_edit_split_merge_revisions(mgr: Api, kb: dict):
    doc = _doc(mgr, kb)
    regen = mgr.post(f"/api/v1/documents/{doc['id']}/chunk", json={"config": {"strategy": "heading", "chunk_size": 300,
                                                                              "chunk_overlap": 0, "min_chunk_size": 0}})
    assert regen.status_code == 201, regen.text
    chunks = mgr.get(f"/api/v1/documents/{doc['id']}/chunks").json()["chunks"]
    first = chunks[0]
    edited = mgr.patch(f"/api/v1/chunks/{first['id']}", json={"content": first["content"] + "\n\nReviewer note: verified.",
                                                               "reason": "add note"}).json()
    assert edited["review_status"] == "edited" and edited["content_checksum"] != first["content_checksum"]
    revs = mgr.get(f"/api/v1/chunks/{first['id']}/revisions").json()
    assert [r["revision_number"] for r in revs] == [2, 1] and revs[0]["is_current"]
    target = next(c for c in chunks if "Sticky sessions" in (c["heading_path"] or []))
    pos = target["content"].index("Enable")
    split = mgr.post(f"/api/v1/chunks/{target['id']}/split", json={"position": pos}).json()["chunks"]
    assert len(split) == 2 and split[1]["content"].startswith("Enable")
    merged = mgr.post("/api/v1/chunks/merge", json={"chunk_ids": [split[0]["id"], split[1]["id"]]})
    assert merged.status_code == 200, merged.text
    after = mgr.get(f"/api/v1/documents/{doc['id']}/chunks").json()["chunks"]
    assert [c["chunk_index"] for c in after] == list(range(len(after)))
    assert len(after) == len(chunks)


def test_approve_embed_publish_and_search(mgr: Api, kb: dict):
    doc = _doc(mgr, kb)
    data = mgr.get(f"/api/v1/documents/{doc['id']}/chunks").json()
    set_id = data["chunk_set"]["id"]
    blocked = mgr.post(f"/api/v1/chunk-sets/{set_id}/publish", json={"embed_if_needed": False})
    assert blocked.status_code == 409  # review incomplete
    assert mgr.post(f"/api/v1/chunk-sets/{set_id}/approve-all").json()["approved"] == len(data["chunks"])
    pub = mgr.post(f"/api/v1/chunk-sets/{set_id}/publish", json={"embed_if_needed": True}).json()
    assert pub["status"] == "embedding"
    job = mgr.wait_job(str(pub["job"]["id"]))
    assert job["status"] == "succeeded" and job["result"]["publish"]["published_chunks"] == len(data["chunks"])
    assert mgr.wait_status(doc["id"], {"indexed"})["active_version_id"]
    for method in ("vector", "keyword", "hybrid"):
        res = mgr.search(method, "load balancer health check marks backend unhealthy", kb_ids=[kb["id"]], top_k=3)
        assert res["results"], method
        top = res["results"][0]
        assert top["document_id"] == doc["id"] and "Health check" in " ".join(top["heading_path"]), (method, top["heading_path"])
    kw = mgr.search("keyword", "LB-TLS-0007", kb_ids=[kb["id"]], top_k=3)
    assert kw["results"] and "TLS" in kw["results"][0]["heading_path"][-1]
    # Vector rows exist for every approved chunk, from the registered model revision.
    with app_db() as conn, conn.cursor() as cur:
        me = mgr.get("/api/v1/me").json()
        set_ctx(cur, me["organization"]["id"], me["user"]["id"], "", 3)
        cur.execute("""SELECT count(*), count(DISTINCT e.model_revision) FROM chunk_embeddings e
                       JOIN document_chunks c ON c.id = e.chunk_id WHERE c.chunk_set_id = %s""", (set_id,))
        n, revs = cur.fetchone()
        assert n == len(data["chunks"]) and revs == 1


def test_published_chunk_edit_keeps_old_revision_until_reembedded(mgr: Api, kb: dict):
    doc = _doc(mgr, kb)
    chunks = mgr.get(f"/api/v1/documents/{doc['id']}/chunks").json()["chunks"]
    tls = next(c for c in chunks if "TLS certificates" in (c["heading_path"] or []))
    new_text = tls["content"].replace("chain is incomplete", "chain is incomplete or expired (synthetic edit)")
    e = mgr.patch(f"/api/v1/chunks/{tls['id']}", json={"content": new_text}).json()
    assert e["searchable"] and e["stale_published"]  # old revision still served
    hit = mgr.search("keyword", "LB-TLS-0007", kb_ids=[kb["id"]], top_k=1)["results"][0]
    assert hit["chunk_id"] == tls["id"] and "expired" not in hit["content"]
    a = mgr.post(f"/api/v1/chunks/{tls['id']}/approve").json()
    assert a["outcome"] == "needs_embedding" and a["embedding_job"]
    assert mgr.wait_job(str(a["embedding_job"]["id"]))["status"] == "succeeded"
    hit = mgr.search("keyword", "LB-TLS-0007", kb_ids=[kb["id"]], top_k=1)["results"][0]
    assert "expired" in hit["content"]  # new revision activated atomically with its vector


def test_new_version_activation(mgr: Api, kb: dict):
    doc = _doc(mgr, kb)
    r = mgr.post(f"/api/v1/documents/{doc['id']}/versions", files={"file": ("lb-guide.md", V2.encode())})
    assert r.status_code == 202, r.text
    time.sleep(2)
    d = mgr.wait_status(doc["id"], {"review_required", "indexed"})
    # Until the new version is published, search still serves version 1.
    assert mgr.search("keyword", "LB-TLS-0007", kb_ids=[kb["id"]], top_k=3)["results"]
    data = mgr.get(f"/api/v1/documents/{doc['id']}/chunks").json()
    assert data["chunk_set"]["status"] == "draft" and data["chunk_set"]["document_version_id"] != d["active_version_id"]
    set_id = data["chunk_set"]["id"]
    mgr.post(f"/api/v1/chunk-sets/{set_id}/approve-all")
    pub = mgr.post(f"/api/v1/chunk-sets/{set_id}/publish", json={"embed_if_needed": True}).json()
    assert mgr.wait_job(str(pub["job"]["id"]))["status"] == "succeeded"
    new = mgr.wait_status(doc["id"], {"indexed"})
    assert new["active_version_id"] == data["chunk_set"]["document_version_id"]
    assert not [x for x in mgr.search("keyword", "LB-TLS-0007", kb_ids=[kb["id"]], top_k=5)["results"]
                if "LB-TLS-0007" in x["content"]]
    assert mgr.search("keyword", "LB-TLS-0099", kb_ids=[kb["id"]], top_k=1)["results"]
    sets = {s["status"] for s in mgr.get(f"/api/v1/documents/{doc['id']}/chunk-sets").json()}
    assert {"published", "superseded"} <= sets


def test_compare_and_context_preview(mgr: Api, kb: dict):
    r = mgr.post("/api/v1/search/compare", json={"query": "sticky sessions cookie", "kb_ids": [kb["id"]], "top_k": 3})
    assert r.status_code == 200 and len(r.json()["runs"]) == 3
    ctx = mgr.post("/api/v1/search/context-preview", json={"query": "sticky sessions cookie", "kb_ids": [kb["id"]], "top_k": 3}).json()
    assert ctx["llm_connected"] is False and ctx["sources"] and "[1]" in ctx["prompt_preview"]


def test_delete_removes_from_search(mgr: Api, kb: dict):
    doc = _doc(mgr, kb)
    r = mgr.delete(f"/api/v1/documents/{doc['id']}")
    assert r.status_code == 200 and r.json()["vectors_removed"] > 0
    assert mgr.get(f"/api/v1/documents/{doc['id']}").status_code == 404
    for method in ("vector", "keyword", "hybrid"):
        res = mgr.search(method, "load balancer health check sticky sessions TLS", kb_ids=[kb["id"]], top_k=10)
        assert not [x for x in res["results"] if x["document_id"] == doc["id"]], method


IDENT_DOC = """# Synthetic Patch Note

> SYNTHETIC test document.

## Backdoored compression library

Hosts running xz 5.6.0 are affected by CVE-2024-3094. The build server 10.91.7.23 pulled the
package; clients then failed with ERROR 2003 when the database host was isolated.
"""


def test_worker_writes_exact_identifiers(mgr: Api, kb: dict):
    """Regression: revisions written by the Celery worker must carry the derived identifiers
    column, or exact CVE/IP/error-code matching silently degrades to plain full-text search."""
    doc = mgr.ingest_and_publish(kb["id"], "patch-note.md", IDENT_DOC.encode(), title="Synthetic patch note")
    with app_db() as conn, conn.cursor() as cur:
        me = mgr.get("/api/v1/me").json()
        set_ctx(cur, me["organization"]["id"], me["user"]["id"], "", 3)
        cur.execute("""SELECT r.identifiers FROM document_chunks c JOIN chunk_revisions r ON r.id = c.published_revision_id
                       JOIN documents d ON d.id = c.document_id WHERE d.id = %s""", (doc["id"],))
        stored = {v for (vals,) in cur.fetchall() for v in vals}
    assert {"cve-2024-3094", "10.91.7.23", "error 2003"} <= stored, stored
    for query, value in (("CVE-2024-3094", "cve-2024-3094"), ("10.91.7.23", "10.91.7.23")):
        res = mgr.search("keyword", query, kb_ids=[kb["id"]], record=False)
        top = res["results"][0]
        assert top["document_id"] == doc["id"]
        assert value in [m["value"].lower() for m in top["matched_identifiers"]], top["matched_identifiers"]
