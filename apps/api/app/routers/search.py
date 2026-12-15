"""Search Lab APIs: vector, keyword and hybrid retrieval, comparison, context preview, feedback.

Results are retrieved knowledge chunks only. No generative answer is produced. Similarity
scores are cosine similarities and keyword scores are full-text ranks; neither is a
probability that a result is correct.
"""
from __future__ import annotations

import csv
import io
import time
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from retrieval.context import build_context_package
from retrieval.search import (
    KEYWORD_SCORE_TYPE,
    SearchFilters,
    SearchParams,
    fetch_parent_context,
    hybrid_merge,
    keyword_search,
    vector_search,
)
from security.file_validation import neutralize_spreadsheet_formula
from shared.config import get_settings
from shared.embeddings_client import EmbeddingServiceError, get_embedding_client
from shared.identifiers import query_identifiers
from shared.models import (
    EmbeddingModel,
    EvaluationDataset,
    EvaluationQuery,
    RelevanceJudgment,
    SearchTestResult,
    SearchTestRun,
    utcnow,
)
from shared.text import detect_language

from ..common import Pagination, iso, page
from ..deps import RequestCtx, rate_limit, require
from ..errors import ApiError, bad_request, not_found
from ..observability import SEARCH_LATENCY, SEARCH_RESULTS
from .chunking import _counter

router = APIRouter(prefix="/api/v1/search", tags=["search"])
Method = Literal["semantic", "vector", "keyword", "hybrid"]  # "vector" is the original name of "semantic"


def canonical(method: str) -> str:
    """Internal and stored method name ("semantic" is stored as "vector" for compatibility)."""
    return "vector" if method in ("vector", "semantic") else method


def mode_name(method: str) -> str:
    return "semantic" if method in ("vector", "semantic") else method


def _s():  # noqa: ANN202 - settings shortcut for default factories
    return get_settings()


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    kb_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    document_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    languages: list[str] = Field(default_factory=list, max_length=5)
    classifications: list[Literal["public", "internal", "confidential", "restricted"]] = Field(default_factory=list)
    source_types: list[str] = Field(default_factory=list, max_length=5)
    metadata: dict[str, Any] = Field(default_factory=dict)
    chunk_set_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10,
                                           description="Experiment scope: search approved chunks of these sets instead of the published versions")
    top_k: int = Field(default_factory=lambda: _s().search_final_k, ge=1, le=50,
                       description="Final result count (HYBRID_TOP_K)")
    vector_candidates: int = Field(default_factory=lambda: _s().search_vector_candidates, ge=1, le=200,
                                   description="Semantic candidates before fusion (SEMANTIC_TOP_K)")
    keyword_candidates: int = Field(default_factory=lambda: _s().search_keyword_candidates, ge=1, le=200,
                                    description="Keyword candidates before fusion (KEYWORD_TOP_K)")
    rrf_k: int = Field(default_factory=lambda: _s().search_rrf_k, ge=1, le=1000, description="RRF constant k (RRF_K)")
    min_similarity: float | None = Field(None, ge=-1, le=1)
    include_parent: bool = False
    record: bool = True


class Variant(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    method: Method
    chunk_set_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    top_k: int | None = Field(None, ge=1, le=50)
    min_similarity: float | None = Field(None, ge=-1, le=1)


class CompareRequest(SearchRequest):
    methods: list[Method] = Field(default_factory=lambda: ["semantic", "keyword", "hybrid"], max_length=4)
    variants: list[Variant] = Field(default_factory=list, max_length=6)


class ContextRequest(SearchRequest):
    method: Method = "hybrid"
    budget_tokens: int = Field(3000, ge=256, le=7000)


class Feedback(BaseModel):
    relevance: Literal["relevant", "irrelevant"] | None


class SaveQuery(BaseModel):
    dataset_id: uuid.UUID | None = None
    dataset_name: str | None = Field(None, min_length=2, max_length=120)
    category: str | None = Field(None, max_length=60)
    language: str | None = Field(None, max_length=16)
    judge_by: Literal["chunk", "section", "document"] = "section"


def _filters(req: SearchRequest, chunk_set_ids: list[uuid.UUID] | None = None) -> SearchFilters:
    return SearchFilters(kb_ids=req.kb_ids, document_ids=req.document_ids, languages=req.languages,
                         classifications=list(req.classifications), source_types=req.source_types, metadata=req.metadata,
                         chunk_set_ids=chunk_set_ids if chunk_set_ids is not None else req.chunk_set_ids)


def _model(ctx: RequestCtx) -> EmbeddingModel:
    m = ctx.db.scalar(select(EmbeddingModel).where(EmbeddingModel.key == get_settings().embed_model_key))
    if m is None:
        raise ApiError(503, "model_not_registered", "The embedding model is not registered")
    return m


def _result_out(r: dict[str, Any], rank: int) -> dict[str, Any]:
    return {
        "rank": rank, "chunk_id": r["chunk_id"], "revision_id": r["revision_id"], "chunk_set_id": r["chunk_set_id"],
        "document_id": r["document_id"], "document_title": r["document_title"], "original_filename": r["original_filename"],
        "kb_id": r["kb_id"], "kb_name": r["kb_name"], "classification": r["classification"], "language": r["language"],
        "source_type": r["source_type"], "chunk_index": r["chunk_index"], "heading": r["heading"],
        "heading_path": r["heading_path"], "content": r["content"], "token_count": r["token_count"],
        "source_page": r["source_page"], "source_page_end": r["source_page_end"], "source_section": r["source_section"],
        "start_offset": r["start_offset"], "end_offset": r["end_offset"], "chunk_role": r["chunk_role"],
        "parent_chunk_id": r["parent_chunk_id"], "chunking_strategy": r["strategy"], "chunk_size": r.get("chunk_size"),
        "chunk_overlap": r.get("chunk_overlap"), "configuration_name": r.get("configuration_name"),
        "chunk_set_status": r["chunk_set_status"],
        "vector_similarity": round(float(r["vector_similarity"]), 6) if r.get("vector_similarity") is not None else None,
        "vector_rank": r.get("vector_rank"),
        "keyword_score": round(float(r["keyword_score"]), 6) if r.get("keyword_score") is not None else None,
        "keyword_rank": r.get("keyword_rank"),
        "hybrid_score": r.get("hybrid_score"),
        "parent_context": r.get("parent_context"),
        "sections": (r.get("chunk_metadata") or {}).get("sections") or [],
        "final_rank": rank,
        "matched_identifiers": r.get("matched_identifiers") or [],
        "scores": {
            "semantic": None if r.get("vector_rank") is None else {
                "similarity": round(float(r["vector_similarity"]), 6),
                "distance": round(float(r["vector_distance"]), 6) if r.get("vector_distance") is not None else None,
                "rank": r["vector_rank"], "metric": "cosine similarity = 1 - cosine distance"},
            "keyword": None if r.get("keyword_rank") is None else {
                "score": round(float(r["keyword_score"]), 6), "fts_rank": round(float(r.get("fts_rank") or 0), 6),
                "exact_matches": len(r.get("matched_identifiers") or []), "rank": r["keyword_rank"],
                "metric": "ts_rank_cd + exact-identifier boost (not BM25)"},
            "rrf": None if r.get("hybrid_score") is None else {
                "score": r["hybrid_score"], "contributions": r.get("rrf_contributions") or {}},
        },
    }


def run_search(ctx: RequestCtx, req: SearchRequest, method: Method, *, chunk_set_ids: list[uuid.UUID] | None = None,
               top_k: int | None = None, min_similarity: float | None = None, compare_group: uuid.UUID | None = None,
               label: str | None = None, evaluation_run_id: uuid.UUID | None = None, record: bool | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    requested, method = method, canonical(method)
    filters = _filters(req, chunk_set_ids)
    if filters.chunk_set_ids and not ctx.principal.has("chunk.preview"):
        raise ApiError(403, "forbidden", "Searching draft chunk sets requires chunk.preview")
    k = top_k or req.top_k
    params = SearchParams(top_k=k, vector_candidates=max(req.vector_candidates, k), keyword_candidates=max(req.keyword_candidates, k),
                          rrf_k=req.rrf_k, min_similarity=min_similarity if min_similarity is not None else req.min_similarity,
                          ef_search=get_settings().hnsw_ef_search)
    timings: dict[str, float] = {}
    model = _model(ctx) if method in ("vector", "hybrid") else None
    vec_rows: list[dict] = []
    kw_rows: list[dict] = []
    if model is not None:
        te = time.perf_counter()
        try:
            qv = get_embedding_client().embed_query(req.query)
        except EmbeddingServiceError as exc:
            raise ApiError(503, "embedding_unavailable", f"Query embedding failed: {exc}") from exc
        if qv.revision != model.revision:
            raise ApiError(409, "model_mismatch", "The embedding service revision differs from the indexed model; "
                                                  "vectors from incompatible models are never compared")
        timings["query_embedding_ms"] = round((time.perf_counter() - te) * 1000, 1)
        vec_rows, timings["vector_ms"] = vector_search(ctx.db, qv.vectors[0], model.id, filters,
                                                       params.vector_candidates if method == "hybrid" else k, params)
    if method in ("keyword", "hybrid"):
        kw_rows, timings["keyword_ms"] = keyword_search(ctx.db, req.query, filters,
                                                        params.keyword_candidates if method == "hybrid" else k,
                                                        exact_boost=get_settings().keyword_exact_boost)
    if method == "vector":
        rows = vec_rows[:k]
    elif method == "keyword":
        rows = kw_rows[:k]
    else:
        tf = time.perf_counter()
        rows = hybrid_merge(vec_rows, kw_rows, params)
        timings["fusion_ms"] = round((time.perf_counter() - tf) * 1000, 2)
    if req.include_parent:
        parents = fetch_parent_context(ctx.db, [r["parent_chunk_id"] for r in rows if r.get("parent_chunk_id")])
        for r in rows:
            if r.get("parent_chunk_id") in parents:
                r["parent_context"] = parents[r["parent_chunk_id"]]
    total_ms = round((time.perf_counter() - t0) * 1000, 1)
    timings = {k_: round(v, 1) for k_, v in timings.items()}
    timings["total_ms"] = total_ms
    SEARCH_LATENCY.labels(method).observe(total_ms / 1000)
    SEARCH_RESULTS.labels(method).observe(len(rows))
    results = [_result_out(r, i) for i, r in enumerate(rows, start=1)]
    run_id = None
    if record if record is not None else req.record:
        run = SearchTestRun(org_id=ctx.org_id, user_id=ctx.user_id, query_text=req.query, query_language=detect_language(req.query),
                            method=method, params={"top_k": k, "vector_candidates": params.vector_candidates,
                                                   "keyword_candidates": params.keyword_candidates, "rrf_k": params.rrf_k,
                                                   "min_similarity": params.min_similarity, "label": label},
                            filters={"kb_ids": [str(x) for x in filters.kb_ids], "document_ids": [str(x) for x in filters.document_ids],
                                     "languages": filters.languages, "classifications": filters.classifications,
                                     "chunk_set_ids": [str(x) for x in filters.chunk_set_ids]},
                            result_count=len(results), latency_ms=total_ms, timings=timings,
                            embedding_model_id=model.id if model else None, compare_group_id=compare_group,
                            evaluation_run_id=evaluation_run_id)
        ctx.db.add(run)
        ctx.db.flush()
        run_id = run.id
        for res in results:
            row = SearchTestResult(org_id=ctx.org_id, run_id=run.id, rank=res["rank"], chunk_id=res["chunk_id"],
                                   revision_id=res["revision_id"], document_id=res["document_id"], chunk_set_id=res["chunk_set_id"],
                                   vector_score=res["vector_similarity"], keyword_score=res["keyword_score"],
                                   hybrid_score=res["hybrid_score"])
            ctx.db.add(row)
            ctx.db.flush()
            res["result_id"] = row.id
    return {
        "run_id": run_id, "label": label, "method": requested, "mode": mode_name(method), "query": req.query,
        "query_language": detect_language(req.query), "results": results, "timings": timings,
        "retrievers": {"semantic": {"executed": model is not None, "candidates": len(vec_rows)},
                       "keyword": {"executed": method in ("keyword", "hybrid"), "candidates": len(kw_rows)},
                       "fusion": "rrf" if method == "hybrid" else None},
        "query_identifiers": [{"kind": i.kind, "value": i.value} for i in query_identifiers(req.query)]
        if method in ("keyword", "hybrid") else [],
        "keyword_score_type": KEYWORD_SCORE_TYPE,
        "embedding_model": {"key": model.key, "name": model.model_name, "revision": model.revision} if model else None,
        "params": {"top_k": k, "vector_candidates": params.vector_candidates, "keyword_candidates": params.keyword_candidates,
                   "rrf_k": params.rrf_k, "min_similarity": params.min_similarity},
        "scope": "experiment" if filters.chunk_set_ids else "published",
        "notice": "Similarity and keyword scores rank results; they are not probabilities of correctness.",
    }


def _search_endpoint(method: Method):  # noqa: ANN202
    def endpoint(body: SearchRequest, ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
        rate_limit(ctx.principal, "search", get_settings().rate_limit_search_per_min)
        out = run_search(ctx, body, method)
        ctx.db.commit()
        return out

    endpoint.__name__ = f"search_{method}"
    return endpoint


@router.get("/config", summary="Configured retrieval defaults (SEMANTIC_TOP_K, KEYWORD_TOP_K, HYBRID_TOP_K, RRF_K)")
def search_config(ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    s = get_settings()
    return {"semantic_top_k": s.search_vector_candidates, "keyword_top_k": s.search_keyword_candidates,
            "hybrid_top_k": s.search_final_k, "rrf_k": s.search_rrf_k, "keyword_exact_boost": s.keyword_exact_boost,
            "modes": ["semantic", "keyword", "hybrid"], "similarity": "cosine similarity = 1 - cosine distance",
            "keyword_score_type": KEYWORD_SCORE_TYPE, "rrf_formula": "RRF(chunk) = sum over lists of 1 / (k + rank), rank 1-based"}


router.post("/semantic", summary="Semantic search (local BGE-M3 query embedding + pgvector cosine similarity)")(_search_endpoint("semantic"))
router.post("/vector", summary="Semantic search under its original name (same as /semantic)")(_search_endpoint("vector"))
router.post("/keyword", summary="Keyword search (PostgreSQL full text + exact identifiers + Khmer n-grams)")(_search_endpoint("keyword"))
router.post("/hybrid", summary="Hybrid search (Reciprocal Rank Fusion of vector and keyword rankings)")(_search_endpoint("hybrid"))


@router.post("/compare", summary="Compare retrieval methods and chunking variants side by side")
def compare(body: CompareRequest, ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    rate_limit(ctx.principal, "search", get_settings().rate_limit_search_per_min)
    group = uuid.uuid4()
    runs = []
    if body.variants:
        for v in body.variants:
            runs.append(run_search(ctx, body, v.method, chunk_set_ids=v.chunk_set_ids or None, top_k=v.top_k,
                                   min_similarity=v.min_similarity, compare_group=group, label=v.label))
    else:
        for m in dict.fromkeys(body.methods):
            runs.append(run_search(ctx, body, m, compare_group=group, label=m))
    ids = [{str(r["chunk_id"]) for r in run["results"]} for run in runs]
    overlap = [[round(len(a & b) / len(a | b), 3) if (a | b) else 1.0 for b in ids] for a in ids]
    ctx.db.commit()
    return {"compare_group_id": group, "runs": runs, "overlap_jaccard": overlap, "labels": [r["label"] for r in runs]}


@router.post("/context-preview", summary="Preview the context package a future LLM would receive (not sent anywhere)")
def context_preview(body: ContextRequest, ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    rate_limit(ctx.principal, "search", get_settings().rate_limit_search_per_min)
    out = run_search(ctx, body, body.method, record=False)
    pkg = build_context_package(body.query, out["results"], _counter(), body.budget_tokens)
    ctx.audit("search.context_preview", "search", None, details={"sources": len(pkg["sources"])})
    ctx.db.commit()
    return {**pkg, "method": body.method, "timings": out["timings"]}


@router.post("/results/{result_id}/feedback", summary="Mark a search result relevant or irrelevant")
def feedback(result_id: uuid.UUID, body: Feedback, ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    r = ctx.db.get(SearchTestResult, result_id)
    if r is None:
        raise not_found("Search result")
    run = ctx.db.get(SearchTestRun, r.run_id)
    if run.user_id != ctx.user_id and not ctx.principal.has("evaluation.manage"):
        raise ApiError(403, "forbidden", "You can only judge your own search results")
    r.feedback, r.feedback_by, r.feedback_at = body.relevance, ctx.user_id, utcnow() if body.relevance else None
    ctx.db.commit()
    return {"result_id": r.id, "feedback": r.feedback}


@router.get("/runs", summary="Recent search test runs")
def runs(p: Pagination = Depends(), mine: bool = False, ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    stmt = select(SearchTestRun).where(SearchTestRun.evaluation_run_id.is_(None))
    if mine or not ctx.principal.has("evaluation.manage"):
        stmt = stmt.where(SearchTestRun.user_id == ctx.user_id)
    total = ctx.db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = ctx.db.scalars(stmt.order_by(SearchTestRun.created_at.desc()).limit(p.limit).offset(p.offset)).all()
    return page([{"id": r.id, "query": r.query_text, "language": r.query_language, "method": r.method, "result_count": r.result_count,
                  "latency_ms": r.latency_ms, "label": r.params.get("label"), "compare_group_id": r.compare_group_id,
                  "created_at": iso(r.created_at)} for r in rows], total, p)


@router.get("/runs/{run_id}", summary="A recorded search run with its results and feedback")
def run_detail(run_id: uuid.UUID, ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    run = ctx.db.get(SearchTestRun, run_id)
    if run is None or (run.user_id != ctx.user_id and not ctx.principal.has("evaluation.manage")):
        raise not_found("Search run")
    results = ctx.db.scalars(select(SearchTestResult).where(SearchTestResult.run_id == run.id).order_by(SearchTestResult.rank)).all()
    return {"id": run.id, "query": run.query_text, "method": run.method, "params": run.params, "filters": run.filters,
            "latency_ms": run.latency_ms, "timings": run.timings, "created_at": iso(run.created_at),
            "results": [{"result_id": x.id, "rank": x.rank, "chunk_id": x.chunk_id, "document_id": x.document_id,
                         "vector_score": x.vector_score, "keyword_score": x.keyword_score, "hybrid_score": x.hybrid_score,
                         "feedback": x.feedback} for x in results]}


@router.post("/runs/{run_id}/save-query", status_code=201, summary="Save the query and its feedback as an evaluation query")
def save_query(run_id: uuid.UUID, body: SaveQuery, ctx: RequestCtx = Depends(require("search.execute", "evaluation.manage"))) -> dict:
    from shared.models import DocumentChunk

    run = ctx.db.get(SearchTestRun, run_id)
    if run is None:
        raise not_found("Search run")
    if body.dataset_id:
        ds = ctx.db.get(EvaluationDataset, body.dataset_id)
        if ds is None:
            raise not_found("Evaluation dataset")
    else:
        if not body.dataset_name:
            raise bad_request("dataset_required", "Provide dataset_id or dataset_name")
        ds = ctx.db.scalar(select(EvaluationDataset).where(EvaluationDataset.name == body.dataset_name)) or EvaluationDataset(
            org_id=ctx.org_id, name=body.dataset_name, description="Saved from Search Lab", created_by=ctx.user_id)
        ctx.db.add(ds)
        ctx.db.flush()
    results = ctx.db.scalars(select(SearchTestResult).where(SearchTestResult.run_id == run.id, SearchTestResult.feedback.is_not(None))).all()
    q = EvaluationQuery(org_id=ctx.org_id, dataset_id=ds.id, query_text=run.query_text, language=body.language or run.query_language,
                        category=body.category, created_by=ctx.user_id,
                        expected_chunk_ids=[r.chunk_id for r in results if r.feedback == "relevant"],
                        expected_document_ids=sorted({r.document_id for r in results if r.feedback == "relevant"}))
    ctx.db.add(q)
    ctx.db.flush()
    added = 0
    for r in results:
        grade = 2 if r.feedback == "relevant" else 0
        if body.judge_by == "chunk":
            ctx.db.add(RelevanceJudgment(org_id=ctx.org_id, query_id=q.id, target_type="chunk", chunk_id=r.chunk_id, grade=grade,
                                         source="search_feedback", judged_by=ctx.user_id))
        elif body.judge_by == "document":
            ctx.db.add(RelevanceJudgment(org_id=ctx.org_id, query_id=q.id, target_type="document", document_id=r.document_id,
                                         grade=grade, source="search_feedback", judged_by=ctx.user_id))
        else:
            chunk = ctx.db.get(DocumentChunk, r.chunk_id)
            section = (chunk.heading_path[-1] if chunk and chunk.heading_path else None)
            if section:
                ctx.db.add(RelevanceJudgment(org_id=ctx.org_id, query_id=q.id, target_type="section", document_id=r.document_id,
                                             section_match=section, grade=grade, source="search_feedback", judged_by=ctx.user_id))
            else:
                ctx.db.add(RelevanceJudgment(org_id=ctx.org_id, query_id=q.id, target_type="chunk", chunk_id=r.chunk_id,
                                             grade=grade, source="search_feedback", judged_by=ctx.user_id))
        added += 1
    ctx.audit("evaluation.query_saved", "evaluation_dataset", ds.id, details={"judgments": added})
    ctx.db.commit()
    return {"dataset_id": ds.id, "query_id": q.id, "judgments": added}


@router.get("/runs/{run_id}/export", summary="Export a search run (only results you can still access)")
def export(run_id: uuid.UUID, format: Literal["csv", "json"] = Query("csv"), ctx: RequestCtx = Depends(require("search.execute"))):
    from shared.models import ChunkRevision, Document

    run = ctx.db.get(SearchTestRun, run_id)
    if run is None or (run.user_id != ctx.user_id and not ctx.principal.has("evaluation.manage")):
        raise not_found("Search run")
    results = ctx.db.scalars(select(SearchTestResult).where(SearchTestResult.run_id == run.id).order_by(SearchTestResult.rank)).all()
    rows = []
    for x in results:
        rev = ctx.db.get(ChunkRevision, x.revision_id) if x.revision_id else None  # RLS re-checks access at export time
        doc = ctx.db.get(Document, x.document_id) if x.document_id else None
        if rev is None or doc is None or doc.deleted_at is not None:
            continue
        rows.append({"rank": x.rank, "document": doc.title, "chunk_id": str(x.chunk_id), "heading": rev.heading or "",
                     "vector_similarity": x.vector_score, "keyword_score": x.keyword_score, "hybrid_score": x.hybrid_score,
                     "feedback": x.feedback or "", "content": rev.content})
    ctx.audit("search.export", "search_run", run.id, details={"rows": len(rows), "format": format})
    ctx.db.commit()
    if format == "json":
        return {"run_id": run.id, "query": run.query_text, "method": run.method, "results": rows}
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()) if rows else ["rank"])
    w.writeheader()
    for r in rows:
        w.writerow({k: neutralize_spreadsheet_formula(str(v)) if isinstance(v, str) else v for k, v in r.items()})
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="search-{run.id}.csv"'})
