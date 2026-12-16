#!/usr/bin/env python3
"""Retrieval benchmark: keyword vs semantic vs hybrid on the SYNTHETIC datasets (run with `make benchmark`).

Runs inside the rag-api container. Every number in the report is measured on this deployment at run
time; nothing is estimated except where a line says so. Sections that could not run are reported as
NOT_TESTED with the reason.

Measures:
  - Precision@k, Recall@k, MRR, nDCG@k for k = 5, 10, 20 (evaluation API, the same code path as the UI)
  - search latency mean / p50 / p95 per method, by language and by query category
  - query embedding latency (local BGE-M3) and batch embedding throughput
  - HNSW recall against exact (sequential scan) nearest-neighbour search, with and without a selective filter
  - ingestion throughput from the recorded ingest/embed job timings
  - measured database, table and index sizes
  - container CPU / RAM samples (collected on the host by `make benchmark` with `docker stats`)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import platform
import statistics
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, "/app/repo-tests")

DATASETS = ["KESSOR RAG Lab synthetic retrieval set v1", "KESSOR RAG Lab hybrid search benchmark v1"]
KS = (5, 10, 20)
METHODS = ("vector", "keyword", "hybrid")
LABEL = {"vector": "semantic", "keyword": "keyword", "hybrid": "hybrid"}
REPORTS = Path(os.getenv("EVAL_REPORT_DIR", "/app/reports"))


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    return round(v[min(len(v) - 1, max(0, math.ceil(p * len(v)) - 1))], 1)


def agg(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def mean(key: str) -> float | None:
        vals = [r[key] for r in rows if r.get(key) is not None]
        return round(sum(vals) / len(vals), 4) if vals else None

    lat = [r["latency_ms"] for r in rows if r.get("latency_ms") is not None]
    return {"queries": len(rows), "precision_at_k": mean("precision_at_k"), "recall_at_k": mean("recall_at_k"),
            "mrr": mean("reciprocal_rank"), "ndcg_at_k": mean("ndcg_at_k"),
            "latency_ms_mean": round(sum(lat) / len(lat), 1) if lat else None, "latency_ms_p50": pct(lat, 0.5),
            "latency_ms_p95": pct(lat, 0.95)}


# --------------------------------------------------------------------------- retrieval quality
def run_quality(api: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    listing = api.get("/api/v1/evaluations").json()
    for name in DATASETS:
        ds = next((d for d in listing if d["name"] == name), None)
        if ds is None:
            out[name] = {"status": "NOT_TESTED", "reason": "dataset missing: run `make lab-fixtures` and `make seed`"}
            continue
        detail = api.get(f"/api/v1/evaluations/{ds['id']}").json()
        runs: dict[str, Any] = {}
        for k in KS:
            r = api.post(f"/api/v1/evaluations/{ds['id']}/run", json={"methods": list(METHODS), "k": k})
            r.raise_for_status()
            body = r.json()
            for run in body["runs"]:
                pq = run["per_query"]
                cats: dict[str, list] = {}
                langs: dict[str, list] = {}
                for q in pq:
                    cats.setdefault(q.get("category") or "uncategorized", []).append(q)
                    langs.setdefault(q.get("language") or "unknown", []).append(q)
                runs[f"{LABEL[run['method']]}@{k}"] = {
                    "method": LABEL[run["method"]], "k": k, "overall": agg(pq),
                    "by_language": {lng: agg(v) for lng, v in sorted(langs.items())},
                    "by_category": {c: agg(v) for c, v in sorted(cats.items())},
                    "per_query": [{"query": q["query"], "category": q.get("category"), "language": q.get("language"),
                                   "first_relevant_rank": q.get("first_relevant_rank"), "rr": q.get("reciprocal_rank"),
                                   "latency_ms": q.get("latency_ms"),
                                   "top": (q["top_results"][0]["document_title"] + " > " + q["top_results"][0]["heading"])
                                   if q.get("top_results") else None} for q in pq],
                }
            coverage = body.get("index_coverage")
        out[name] = {"status": "MEASURED", "queries": len(detail["queries"]), "index_coverage": coverage, "runs": runs}
    return out


# --------------------------------------------------------------------------- embeddings
def run_embedding() -> dict[str, Any]:
    from shared.embeddings_client import get_embedding_client

    client = get_embedding_client()
    info = client.models()
    singles = []
    for q in ["MySQL refuses", "Cannot connect to database server", "CVE-2021-44228", "មិនអាចភ្ជាប់ទៅមូលដ្ឋានទិន្នន័យបានទេ",
              "ssh connection refused on port 22", "which components in the webshop SBOM are vulnerable?"] * 2:
        t0 = time.perf_counter()
        b = client.embed([q])
        singles.append((time.perf_counter() - t0) * 1000)
        assert len(b.vectors[0]) == 1024 and all(math.isfinite(x) for x in b.vectors[0])
    passage = ("If MySQL listens only on 127.0.0.1, remote clients cannot connect. Verify that the firewall allows TCP port "
               "3306 from authorized clients and that the mysqld service is running. ") * 6
    batch = [f"{i}. {passage}" for i in range(32)]
    t0 = time.perf_counter()
    bb = client.embed(batch)
    batch_s = time.perf_counter() - t0
    return {"model": {k: info.get(k) for k in ("id", "revision", "dimension", "normalization", "weights_sha256", "device")},
            "query_embedding_ms": {"samples": len(singles), "mean": round(statistics.mean(singles), 1),
                                   "p50": pct(singles, 0.5), "p95": pct(singles, 0.95)},
            "batch_embedding": {"texts": len(batch), "tokens": sum(bb.token_counts), "seconds": round(batch_s, 2),
                                "texts_per_s": round(len(batch) / batch_s, 2),
                                "tokens_per_s": round(sum(bb.token_counts) / batch_s, 1)}}


# --------------------------------------------------------------------------- HNSW vs exact, storage, ingestion
def _tenant():  # noqa: ANN202
    from sqlalchemy import text

    from shared.db import TenantContext, new_session, plain_session

    with plain_session() as s:
        org = s.execute(text("SELECT id FROM organizations WHERE slug = :s"), {"s": os.getenv("DEFAULT_ORG_SLUG", "main")}).scalar()
        roles = tuple(r[0] for r in s.execute(text("SELECT id FROM roles")))
    # Index-quality measurement over every published chunk of the organization (clearance restricted).
    return new_session(TenantContext(org_id=org, user_id=None, role_ids=roles, clearance=3))


def run_index(queries: list[str]) -> dict[str, Any]:
    from sqlalchemy import text

    from retrieval.search import SearchFilters, SearchParams, vector_search
    from shared.embeddings_client import get_embedding_client

    client = get_embedding_client()
    session = _tenant()
    try:
        model_id = session.execute(text("SELECT id FROM embedding_models WHERE key = 'bge-m3'")).scalar()
        kb_small = session.execute(text(
            "SELECT k.id FROM knowledge_bases k JOIN documents d ON d.kb_id = k.id AND d.deleted_at IS NULL "
            "GROUP BY k.id HAVING count(*) >= 1 ORDER BY count(*) ASC, k.id LIMIT 1")).scalar()
        results = []
        for label, filters in (("no filter", SearchFilters()), ("selective filter (smallest knowledge base)",
                                                                 SearchFilters(kb_ids=[kb_small]))):
            recalls, counts_h, counts_e, t_h, t_e = [], [], [], [], []
            for q in queries:
                vec = client.embed([q]).vectors[0]
                params = SearchParams(ef_search=100)
                # Force the HNSW index: on a small corpus the planner otherwise prefers an exact sequential scan.
                session.execute(text("SET LOCAL enable_seqscan = off"))
                session.execute(text("SET LOCAL enable_sort = off"))
                hnsw, ms_h = vector_search(session, vec, model_id, filters, 30, params)
                session.commit()
                session.execute(text("SET LOCAL enable_indexscan = off"))
                session.execute(text("SET LOCAL enable_bitmapscan = off"))
                exact, ms_e = vector_search(session, vec, model_id, filters, 30, params)
                session.commit()
                h, e = {r["chunk_id"] for r in hnsw}, {r["chunk_id"] for r in exact}
                if e:
                    recalls.append(len(h & e) / len(e))
                counts_h.append(len(h))
                counts_e.append(len(e))
                t_h.append(ms_h)
                t_e.append(ms_e)
            results.append({"filter": label, "queries": len(queries), "k": 30,
                            "recall_vs_exact_mean": round(statistics.mean(recalls), 4) if recalls else None,
                            "recall_vs_exact_min": round(min(recalls), 4) if recalls else None,
                            "results_hnsw_mean": round(statistics.mean(counts_h), 1),
                            "results_exact_mean": round(statistics.mean(counts_e), 1),
                            "latency_ms_hnsw_p50": pct(t_h, 0.5), "latency_ms_exact_p50": pct(t_e, 0.5)})
        probe = ("EXPLAIN SELECT chunk_id FROM chunk_embeddings ORDER BY embedding <=> "
                 "(SELECT embedding FROM chunk_embeddings LIMIT 1) LIMIT 30")
        plan_default = "\n".join(r[0] for r in session.execute(text(probe)))
        session.execute(text("SET LOCAL enable_seqscan = off"))
        session.execute(text("SET LOCAL enable_sort = off"))
        plan_forced = "\n".join(r[0] for r in session.execute(text(probe)))
        session.commit()
        vectors = session.execute(text("SELECT count(*) FROM chunk_embeddings")).scalar()
        return {"hnsw": {"settings": "m=16, ef_construction=64, ef_search=max(100, k), iterative_scan=relaxed_order",
                         "vectors_in_organization": vectors, "results": results,
                         "planner_default_uses_hnsw": "hnsw" in plan_default.lower(),
                         "forced_plan_uses_hnsw": "hnsw" in plan_forced.lower(),
                         "plan_default": plan_default, "plan_forced": plan_forced}}
    finally:
        session.close()


def run_storage_ingestion() -> dict[str, Any]:
    from sqlalchemy import text

    session = _tenant()
    try:
        sizes = dict(session.execute(text("""
            SELECT 'database', pg_database_size(current_database()) UNION ALL
            SELECT 'chunk_embeddings (table + TOAST + indexes)', pg_total_relation_size('chunk_embeddings') UNION ALL
            SELECT 'chunk_embeddings HNSW index', coalesce((SELECT sum(pg_relation_size(i.indexrelid)) FROM pg_index i
                   JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_am a ON a.oid = c.relam
                   WHERE i.indrelid = 'chunk_embeddings'::regclass AND a.amname = 'hnsw'), 0) UNION ALL
            SELECT 'chunk_revisions (table + TOAST + indexes)', pg_total_relation_size('chunk_revisions') UNION ALL
            SELECT 'chunk_revisions FTS GIN index', coalesce((SELECT pg_relation_size(c.oid) FROM pg_class c
                   WHERE c.relname = 'chunk_revisions_tsv'), 0) UNION ALL
            SELECT 'chunk_revisions identifiers GIN index', coalesce((SELECT pg_relation_size(c.oid) FROM pg_class c
                   WHERE c.relname = 'chunk_revisions_identifiers'), 0)
        """)).all())
        vectors = session.execute(text("SELECT count(*) FROM chunk_embeddings")).scalar()
        jobs = [dict(r._mapping) for r in session.execute(text("""
            SELECT job_type, count(*) AS jobs,
                   round(avg(extract(epoch FROM finished_at - started_at))::numeric, 2) AS mean_s,
                   round(percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM finished_at - started_at))::numeric, 2) AS p95_s
            FROM ingestion_jobs WHERE status = 'succeeded' AND job_type IN ('ingest', 'embed') AND finished_at IS NOT NULL
            GROUP BY job_type ORDER BY job_type"""))]
        chunks = session.execute(text("""
            SELECT count(*) AS chunks, coalesce(sum(r.token_count), 0) AS tokens
            FROM document_chunks c JOIN chunk_revisions r ON r.id = c.published_revision_id""")).one()._mapping
        return {"storage_bytes": {k: int(v) for k, v in sizes.items()}, "vectors_in_organization": vectors,
                "estimated_raw_vector_bytes": vectors * 1024 * 4, "estimated_pgvector_value_bytes": vectors * (4 * 1024 + 8),
                "ingestion": {"jobs": [{k: (float(v) if hasattr(v, "is_finite") else v) for k, v in j.items()} for j in jobs],
                              "published_chunks": chunks["chunks"], "published_chunk_tokens": int(chunks["tokens"]),
                              "note": "Per-job wall time from recorded job timestamps (worker concurrency and queueing included)."}}
    finally:
        session.close()


# --------------------------------------------------------------------------- docker stats (host samples)
def _num(s: str) -> float:
    return float(s.strip().rstrip("%") or 0)


def _bytes(s: str) -> float:
    s = s.strip()
    units = {"KiB": 1024, "MiB": 1024**2, "GiB": 1024**3, "kB": 1000, "MB": 1000**2, "GB": 1000**3, "B": 1}
    for u, f in units.items():
        if s.endswith(u):
            return float(s[: -len(u)]) * f
    return float(s or 0)


def summarize_stats(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"status": "NOT_TESTED", "reason": "no docker stats samples (run through `make benchmark`)"}
    per: dict[str, dict[str, list[float]]] = {}
    for line in path.read_text().splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if "Name" not in row:
            continue
        d = per.setdefault(row["Name"], {"cpu": [], "mem": []})
        d["cpu"].append(_num(row["CPUPerc"]))
        d["mem"].append(_bytes(row["MemUsage"].split("/")[0]))
    return {"status": "MEASURED" if per else "NOT_TESTED", "samples_per_container": {k: len(v["cpu"]) for k, v in per.items()},
            "containers": {k: {"cpu_percent_mean": round(statistics.mean(v["cpu"]), 1), "cpu_percent_peak": round(max(v["cpu"]), 1),
                               "mem_mib_mean": round(statistics.mean(v["mem"]) / 2**20, 1),
                               "mem_mib_peak": round(max(v["mem"]) / 2**20, 1)} for k, v in sorted(per.items())},
            "note": "docker stats samples taken about every 2 s during the benchmark; 100% = one CPU core."}


# --------------------------------------------------------------------------- report
def markdown(r: dict[str, Any]) -> str:
    L = [f"# Retrieval benchmark ({r['generated_at']})", "",
         "All values were measured on this deployment during this run. Datasets are SYNTHETIC; results describe this "
         "lab corpus, not production retrieval quality.", "", "## Environment", ""]
    host = r.get("host") or {}
    L += [f"- Host CPU: {host.get('cpu_model', 'not recorded')}", f"- Docker VM: {host.get('ncpu', '?')} CPUs, "
          f"{round(int(host.get('mem_total', 0)) / 2**30, 1)} GiB RAM, {host.get('os', '?')}, kernel {host.get('kernel', '?')}",
          f"- Host load average at start: {host.get('loadavg', 'not recorded')}; other running containers on the same Docker VM: "
          f"{host.get('other_containers', 'not recorded')} (they compete for CPU and affect latency)",
          f"- API container Python {r['python']}, platform {r['platform']}",
          f"- Embedding model: {r['embedding']['model'].get('id')} @ {str(r['embedding']['model'].get('revision'))[:12]}, "
          f"dimension {r['embedding']['model'].get('dimension')}",
          f"- Search configuration: {json.dumps(r['search_config'])}", ""]
    for name, ds in r["quality"].items():
        L += [f"## {name}", ""]
        if ds.get("status") != "MEASURED":
            L += [f"NOT_TESTED: {ds.get('reason')}", ""]
            continue
        L += [f"{ds['queries']} queries. Index coverage: {ds.get('index_coverage')}", "",
              "| method | k | P@k | Recall@k | MRR | nDCG@k | latency mean ms | p50 | p95 |", "|---|---|---|---|---|---|---|---|---|"]
        for run in ds["runs"].values():
            o = run["overall"]
            L.append(f"| {run['method']} | {run['k']} | {o['precision_at_k']} | {o['recall_at_k']} | {o['mrr']} | {o['ndcg_at_k']} | "
                     f"{o['latency_ms_mean']} | {o['latency_ms_p50']} | {o['latency_ms_p95']} |")
        L += ["", "### MRR by query category (k=10)", "", "| category | queries | semantic | keyword | hybrid |", "|---|---|---|---|---|"]
        cats = sorted(ds["runs"]["hybrid@10"]["by_category"])
        for c in cats:
            row = [ds["runs"][f"{m}@10"]["by_category"].get(c, {}) for m in ("semantic", "keyword", "hybrid")]
            L.append(f"| {c} | {row[2].get('queries')} | " + " | ".join(str(x.get("mrr")) for x in row) + " |")
        L += ["", "### MRR and Recall@10 by language (k=10)", "", "| language | queries | semantic MRR | keyword MRR | hybrid MRR | hybrid R@10 |",
              "|---|---|---|---|---|---|"]
        for lng in sorted(ds["runs"]["hybrid@10"]["by_language"]):
            row = [ds["runs"][f"{m}@10"]["by_language"].get(lng, {}) for m in ("semantic", "keyword", "hybrid")]
            L.append(f"| {lng} | {row[2].get('queries')} | {row[0].get('mrr')} | {row[1].get('mrr')} | {row[2].get('mrr')} | "
                     f"{row[2].get('recall_at_k')} |")
        L += ["", "### Per query, first relevant rank at k=10 (— = none in the top 10)", "",
              "| query | category | semantic | keyword | hybrid |", "|---|---|---|---|---|"]
        for i, q in enumerate(ds["runs"]["hybrid@10"]["per_query"]):
            ranks = [ds["runs"][f"{m}@10"]["per_query"][i]["first_relevant_rank"] for m in ("semantic", "keyword", "hybrid")]
            L.append(f"| {q['query']} | {q['category']} | " + " | ".join(str(x) if x else "—" for x in ranks) + " |")
        L.append("")
    e = r["embedding"]
    L += ["## Embedding (local BGE-M3, CPU)", "",
          f"- Query embedding latency: mean {e['query_embedding_ms']['mean']} ms, p50 {e['query_embedding_ms']['p50']} ms, "
          f"p95 {e['query_embedding_ms']['p95']} ms ({e['query_embedding_ms']['samples']} single-text requests)",
          f"- Batch: {e['batch_embedding']['texts']} passages, {e['batch_embedding']['tokens']} tokens in "
          f"{e['batch_embedding']['seconds']} s = {e['batch_embedding']['texts_per_s']} passages/s, "
          f"{e['batch_embedding']['tokens_per_s']} tokens/s", ""]
    h = r["index"]["hnsw"]
    L += ["## HNSW recall against exact search (top 30)", "", f"Settings: {h['settings']}. Vectors: {h['vectors_in_organization']}.", "",
          "| filter | queries | mean recall | min recall | results HNSW | results exact | HNSW p50 ms | exact p50 ms |",
          "|---|---|---|---|---|---|---|---|"]
    for x in h["results"]:
        L.append(f"| {x['filter']} | {x['queries']} | {x['recall_vs_exact_mean']} | {x['recall_vs_exact_min']} | {x['results_hnsw_mean']} | "
                 f"{x['results_exact_mean']} | {x['latency_ms_hnsw_p50']} | {x['latency_ms_exact_p50']} |")
    L += ["", f"The HNSW column forces an index-ordered scan (enable_seqscan=off, enable_sort=off); forced plan uses the HNSW index: "
          f"{h.get('forced_plan_uses_hnsw')}. The exact column disables index scans, so PostgreSQL sorts every visible vector. "
          f"With default settings the planner uses HNSW for this corpus: {h.get('planner_default_uses_hnsw')} "
          "(on small tables a sequential scan is cheaper and exact).", "", "Forced plan:", "", "```", h.get("plan_forced", ""), "```", ""]
    si = r["storage_ingestion"]
    L += ["## Storage (measured) and ingestion", "", "| object | bytes |", "|---|---|"]
    L += [f"| {k} | {v:,} |" for k, v in si["storage_bytes"].items()]
    L += ["", f"Vectors: {si['vectors_in_organization']}. Estimated raw float32 = {si['estimated_raw_vector_bytes']:,} bytes; "
          f"pgvector values = {si['estimated_pgvector_value_bytes']:,} bytes (estimates; the measured sizes above include row "
          "overhead, TOAST, old revisions and indexes).", "",
          f"Published chunks: {si['ingestion']['published_chunks']}, tokens {si['ingestion']['published_chunk_tokens']:,}.", "",
          "| job | count | mean s | p95 s |", "|---|---|---|---|"]
    L += [f"| {j['job_type']} | {j['jobs']} | {j['mean_s']} | {j['p95_s']} |" for j in si["ingestion"]["jobs"]]
    L += ["", si["ingestion"]["note"], ""]
    rs = r.get("resources") or {}
    L += ["## Container resources during the benchmark", ""]
    if rs.get("status") != "MEASURED":
        L += [f"NOT_TESTED: {rs.get('reason')}", ""]
    else:
        L += ["| container | samples | CPU % mean | CPU % peak | RAM MiB mean | RAM MiB peak |", "|---|---|---|---|---|---|"]
        L += [f"| {k} | {rs['samples_per_container'][k]} | {v['cpu_percent_mean']} | {v['cpu_percent_peak']} | {v['mem_mib_mean']} | "
              f"{v['mem_mib_peak']} |" for k, v in rs["containers"].items()]
        L += ["", rs["note"], ""]
    L += ["## Not measured", "", "- Reranked retrieval: NOT_TESTED (no reranker is configured; the feature flag is off).",
          "- BGE-M3 sparse or multi-vector retrieval: NOT_TESTED (not implemented; keyword search is PostgreSQL FTS).", ""]
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stats", default=str(REPORTS / "benchmark-docker-stats.jsonl"))
    ap.add_argument("--host", default=str(REPORTS / "benchmark-host.json"))
    ap.add_argument("--finalize", action="store_true", help="only merge docker stats into the last report")
    ap.add_argument("--only", choices=["index"], help="re-measure one section and merge it into the last report")
    a = ap.parse_args()
    latest = REPORTS / "benchmark-latest.json"
    if a.only == "index":
        r = json.loads(latest.read_text())
        queries = sorted({q["query"] for ds in r["quality"].values() if ds.get("status") == "MEASURED"
                          for q in ds["runs"]["hybrid@10"]["per_query"]})
        r["index"] = run_index(queries[:24])
    elif a.finalize:
        r = json.loads(latest.read_text())
        r["resources"] = summarize_stats(Path(a.stats))
        r["host"] = json.loads(Path(a.host).read_text()) if Path(a.host).exists() else {}
    else:
        from support.live import Api

        from shared.config import get_settings

        s = get_settings()
        api = Api("manager.dev")
        t0 = time.time()
        quality = run_quality(api)
        bench = next((d for d in api.get("/api/v1/evaluations").json() if d["name"] == DATASETS[1]), None)
        queries = [q["query_text"] for q in api.get(f"/api/v1/evaluations/{bench['id']}").json()["queries"]] if bench else \
            ["MySQL refuses", "CVE-2021-44228", "ssh connection refused on port 22"]
        r = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "python": platform.python_version(),
             "platform": platform.platform(),
             "search_config": {"SEMANTIC_TOP_K": s.search_vector_candidates, "KEYWORD_TOP_K": s.search_keyword_candidates,
                               "HYBRID_TOP_K": s.search_final_k, "RRF_K": s.search_rrf_k, "KEYWORD_EXACT_BOOST": s.keyword_exact_boost,
                               "HNSW_EF_SEARCH": s.hnsw_ef_search},
             "quality": quality, "embedding": run_embedding(), "index": run_index(queries),
             "storage_ingestion": run_storage_ingestion(), "duration_s": None, "resources": None, "host": {}}
        r["duration_s"] = round(time.time() - t0, 1)
    REPORTS.mkdir(parents=True, exist_ok=True)
    latest.write_text(json.dumps(r, indent=2, ensure_ascii=False, default=str))
    (REPORTS / "benchmark-latest.md").write_text(markdown(r))
    print(f"wrote {latest} and benchmark-latest.md ({r.get('duration_s')} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
