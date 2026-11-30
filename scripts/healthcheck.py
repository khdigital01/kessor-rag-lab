#!/usr/bin/env python3
"""Stack health check (runs inside rag-api: `make health`).

Verifies PostgreSQL, pgvector, Redis, object storage, authentication (Keycloak OIDC), API,
frontend, worker and the embedding model. Exit code 0 only if every check passes.
"""
from __future__ import annotations

import json
import sys
import time

import httpx

from shared.config import get_settings

S = get_settings()
results: list[tuple[str, bool, str]] = []


def check(name: str):  # noqa: ANN201
    def deco(fn):  # noqa: ANN001, ANN202
        t0 = time.perf_counter()
        try:
            detail = fn() or ""
            results.append((name, True, f"{detail} ({(time.perf_counter() - t0) * 1000:.0f} ms)"))
        except Exception as exc:  # noqa: BLE001
            results.append((name, False, f"{type(exc).__name__}: {str(exc)[:160]}"))
        return fn
    return deco


@check("PostgreSQL")
def _pg():
    import psycopg

    with psycopg.connect(host=S.db_host, dbname=S.db_name, user=S.db_user, password=S.db_password, connect_timeout=5) as c:
        return c.execute("SHOW server_version").fetchone()[0]


@check("pgvector")
def _vec():
    import psycopg

    with psycopg.connect(host=S.db_host, dbname=S.db_name, user=S.db_user, password=S.db_password, connect_timeout=5) as c:
        v = c.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()
        assert v, "vector extension missing"
        c.execute("SELECT '[1,2,3]'::vector(3)")
        return f"v{v[0]}"


@check("Redis")
def _redis():
    import redis

    assert redis.Redis.from_url(S.redis_url(0), socket_timeout=3).ping()
    return "PONG"


@check("Object storage")
def _s3():
    from shared.storage import get_storage

    get_storage().ping()
    return f"bucket {S.s3_bucket}"


@check("Authentication (OIDC)")
def _oidc():
    d = httpx.get(f"{S.oidc_internal_base}/.well-known/openid-configuration", timeout=5).json()
    assert d["issuer"] == S.oidc_issuer, f"issuer mismatch {d['issuer']}"
    keys = httpx.get(f"{S.oidc_internal_base}/protocol/openid-connect/certs", timeout=5).json()["keys"]
    assert keys, "no signing keys"
    return f"issuer ok, {len(keys)} keys"


@check("API")
def _api():
    r = httpx.get("http://rag-api:8000/api/v1/health", timeout=5)
    assert r.status_code == 200 and r.json()["status"] == "ok", r.text
    return "ok"


@check("Frontend")
def _web():
    r = httpx.get("http://rag-web:3000/login", timeout=15)
    assert r.status_code == 200, r.status_code
    return f"HTTP {r.status_code}"


@check("Reverse proxy")
def _proxy():
    r = httpx.get("http://rag-proxy:8080/healthz", timeout=5)
    assert r.status_code == 200
    return "ok"


@check("Worker")
def _worker():
    from shared.celery_client import get_celery

    replies = get_celery().control.ping(timeout=3)
    assert replies, "no worker replied"
    return f"{len(replies)} worker(s)"


@check("Embedding model")
def _emb():
    c = httpx.Client(base_url=S.embedding_url, timeout=60, trust_env=False)
    assert c.get("/ready").status_code == 200, "not ready"
    info = c.get("/v1/models").json()["data"][0]
    v = c.post("/v1/embeddings", json={"input": "health check"}).json()
    assert v["dimension"] == 1024
    return f"{info['name']}@{info['revision'][:12]} dim={v['dimension']} device={info['device']}"


if __name__ == "__main__":
    width = max(len(n) for n, _, _ in results)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name.ljust(width)}  {detail}")
    failed = [n for n, ok, _ in results if not ok]
    print(json.dumps({"healthy": not failed, "failed": failed}))
    sys.exit(1 if failed else 0)
