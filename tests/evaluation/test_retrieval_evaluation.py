"""Retrieval evaluation on the SYNTHETIC dataset (created by `make seed`).

Writes measured metrics to tests/evaluation/results/ (mounted at /app/reports in development).
Thresholds are regression guards for the synthetic set only; they say nothing about
production retrieval quality on real production content.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from support.live import Api

pytestmark = pytest.mark.evaluation

DATASET = "KESSOR RAG Lab synthetic retrieval set v1"
REPORT_DIR = Path(os.getenv("EVAL_REPORT_DIR", "/app/reports"))
ACCEPTANCE = ["Customer cannot connect to VPS through SSH.", "មិនអាចភ្ជាប់ទៅ VPS តាម SSH បានទេ", "SSH timeout នៅលើ VPS"]


@pytest.fixture(scope="module")
def api() -> Api:
    return Api("manager.dev")


@pytest.fixture(scope="module")
def dataset(api: Api) -> dict:
    ds = [d for d in api.get("/api/v1/evaluations").json() if d["name"] == DATASET]
    if not ds:
        pytest.skip("synthetic dataset missing; run `make seed` first")
    return api.get(f"/api/v1/evaluations/{ds[0]['id']}").json()


def _write(name: str, payload: dict | str) -> Path:
    target = REPORT_DIR if REPORT_DIR.exists() and os.access(REPORT_DIR, os.W_OK) else Path("/tmp")
    path = target / name
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    return path


def test_run_evaluation_all_methods(api: Api, dataset: dict):
    results = {}
    for k in (5, 10):
        r = api.post(f"/api/v1/evaluations/{dataset['id']}/run", json={"methods": ["vector", "keyword", "hybrid"], "k": k})
        assert r.status_code == 200, r.text
        body = r.json()
        results[k] = body
        for run in body["runs"]:
            assert run["metrics"]["queries"] == len(dataset["queries"])
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    _write(f"evaluation-{stamp}.json", results)
    lines = [f"# Retrieval evaluation ({stamp})", "", f"Dataset: {DATASET} (SYNTHETIC, {len(dataset['queries'])} queries)", "",
             f"Index coverage: {results[10]['index_coverage']}", "",
             "| k | method | P@k | R@k | MRR | nDCG@k | mean latency ms | p95 ms |", "|---|---|---|---|---|---|---|---|"]
    for k, body in results.items():
        for run in body["runs"]:
            m = run["metrics"]
            lines.append(f"| {k} | {run['method']} | {m['precision_at_k']} | {m['recall_at_k']} | {m['mrr']} | {m['ndcg_at_k']} | "
                         f"{m['latency_ms_mean']} | {m['latency_ms_p95']} |")
    lines += ["", "## By language (k=10)", "", "| method | language | queries | MRR | R@k | nDCG@k |", "|---|---|---|---|---|---|"]
    for run in results[10]["runs"]:
        for lang, m in run["metrics"]["by_language"].items():
            lines.append(f"| {run['method']} | {lang} | {m['queries']} | {m['mrr']} | {m['recall_at_k']} | {m['ndcg_at_k']} |")
    lines += ["", "## Per query (hybrid, k=10)", "", "| query | lang | first relevant rank | RR | top result |", "|---|---|---|---|---|"]
    hybrid = next(r for r in results[10]["runs"] if r["method"] == "hybrid")
    for q in hybrid["per_query"]:
        top = q["top_results"][0] if q["top_results"] else {}
        lines.append(f"| {q['query']} | {q['language']} | {q['first_relevant_rank']} | {q['reciprocal_rank']} | "
                     f"{top.get('document_title', '')} > {top.get('heading', '')} |")
    _write("latest.md", "\n".join(lines) + "\n")
    _write("latest.json", results)
    mrr = {run["method"]: run["metrics"]["mrr"] for run in results[10]["runs"]}
    # Regression guards on the synthetic set (not quality claims).
    assert mrr["hybrid"] >= 0.6, mrr
    assert mrr["vector"] >= 0.5, mrr


def test_acceptance_queries_recorded(api: Api):
    rows = []
    for q in ACCEPTANCE:
        for m in ("vector", "keyword", "hybrid"):
            res = api.search(m, q, top_k=3)
            rows.append({"query": q, "method": m, "latency_ms": res["timings"]["total_ms"],
                         "results": [{"rank": r["rank"], "document": r["document_title"], "heading": " > ".join(r["heading_path"]),
                                      "page": r["source_page"], "vector_similarity": r["vector_similarity"],
                                      "keyword_score": r["keyword_score"], "hybrid_score": r["hybrid_score"]} for r in res["results"]]})
    _write("acceptance-queries.json", rows)
    english_hybrid = next(r for r in rows if r["query"] == ACCEPTANCE[0] and r["method"] == "hybrid")
    assert any("SSH" in r["heading"] for r in english_hybrid["results"][:3])
    for q in ACCEPTANCE[1:]:
        hyb = next(r for r in rows if r["query"] == q and r["method"] == "hybrid")
        assert any("SSH" in r["heading"] for r in hyb["results"][:3]), q
