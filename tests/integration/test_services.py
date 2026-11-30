"""Integration: real PostgreSQL/pgvector, Redis, Celery, object storage and embedding service."""
from __future__ import annotations

import math
import uuid

import httpx
import pytest
from support.live import app_db

pytestmark = pytest.mark.integration


def test_postgres_and_pgvector():
    with app_db() as conn, conn.cursor() as cur:
        cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        major, minor, *_ = (int(x) for x in cur.fetchone()[0].split("."))
        assert (major, minor) >= (0, 8)
        cur.execute("SELECT '[1,0,0]'::vector <=> '[0,1,0]'::vector")
        assert math.isclose(cur.fetchone()[0], 1.0)


def test_migrations_applied_schema_present():
    with app_db() as conn, conn.cursor() as cur:
        cur.execute("""SELECT c.relname, c.relrowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                       WHERE n.nspname = 'public' AND c.relkind = 'r'""")
        tables = dict(cur.fetchall())
        for t in ("documents", "document_chunks", "chunk_revisions", "chunk_embeddings", "evaluation_queries", "audit_events"):
            assert tables.get(t) is True, f"{t} missing or without RLS"
        cur.execute("SELECT indexdef FROM pg_indexes WHERE tablename = 'chunk_embeddings' AND indexdef ILIKE '%hnsw%'")
        idx = cur.fetchone()[0]
        assert "vector_cosine_ops" in idx
        cur.execute("SELECT format_type(atttypid, atttypmod) FROM pg_attribute WHERE attrelid = 'chunk_embeddings'::regclass AND attname = 'embedding'")
        assert cur.fetchone()[0] == "vector(1024)"


def test_runtime_roles_cannot_bypass_rls():
    with app_db() as conn, conn.cursor() as cur:
        cur.execute("SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname IN ('rag_app','rag_worker','rag_migrator')")
        rows = {r[0]: r[1:] for r in cur.fetchall()}
        assert set(rows) == {"rag_app", "rag_worker", "rag_migrator"}
        assert all(not su and not bypass for su, bypass in rows.values())
        cur.execute("SELECT current_user")
        assert cur.fetchone()[0] == "rag_app"


def test_redis():
    from app.redis_client import get_redis

    r = get_redis()
    key = f"test:{uuid.uuid4()}"
    r.setex(key, 10, "ok")
    assert r.get(key) == "ok"


def test_celery_worker_responds():
    from shared.celery_client import get_celery

    replies = get_celery().control.ping(timeout=5)
    assert replies, "no Celery worker answered"


def test_object_storage_roundtrip():
    from shared.storage import get_storage

    s = get_storage()
    key = f"tests/{uuid.uuid4()}.txt"
    s.put_bytes(key, b"hello")
    assert s.get_bytes(key) == b"hello"
    s.delete(key)
    assert not s.exists(key)


def test_embedding_service_real_model():
    c = httpx.Client(base_url="http://rag-embedding:8001", timeout=120, trust_env=False)
    assert c.get("/ready").status_code == 200
    info = c.get("/v1/models").json()["data"][0]
    assert info["name"] == "BAAI/bge-m3" and info["dimension"] == 1024 and info["device"] == "cpu"
    texts = ["Customer cannot connect to VPS through SSH.", "SSH connection to the server times out.",
             "Monthly invoice payment methods.", "មិនអាចភ្ជាប់ទៅ VPS តាម SSH បានទេ"]
    body = c.post("/v1/embeddings", json={"input": texts}).json()
    vecs = [d["embedding"] for d in body["data"]]
    assert body["dimension"] == 1024 and body["revision"] == info["revision"]
    for v in vecs:
        assert math.isclose(sum(x * x for x in v), 1.0, rel_tol=1e-3)

    def cos(a, b):
        return sum(x * y for x, y in zip(a, b))

    assert cos(vecs[0], vecs[1]) > cos(vecs[0], vecs[2])  # related > unrelated
    assert cos(vecs[0], vecs[3]) > cos(vecs[3], vecs[2])  # cross-lingual Khmer/English
    again = c.post("/v1/embeddings", json={"input": texts[0]}).json()["data"][0]["embedding"]
    assert max(abs(a - b) for a, b in zip(again, vecs[0])) < 1e-4  # deterministic


def test_embedding_service_rejects_over_limit():
    c = httpx.Client(base_url="http://rag-embedding:8001", timeout=60, trust_env=False)
    r = c.post("/v1/embeddings", json={"input": ["x"] * 65})
    assert r.status_code == 413
