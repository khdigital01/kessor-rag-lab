"""Retrieval evaluation datasets and runs (Precision@k, Recall@k, MRR, nDCG@k, latency, coverage)."""
from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from retrieval.evaluation import Judgment, aggregate, evaluate_query
from shared.models import EvaluationDataset, EvaluationQuery, EvaluationRun, RelevanceJudgment, utcnow

from ..common import get_kb, idempotent, iso
from ..deps import RequestCtx, require
from ..errors import bad_request, not_found
from .search import SearchRequest, run_search

router = APIRouter(prefix="/api/v1/evaluations", tags=["evaluation"])
MAX_QUERIES_PER_RUN = 200


class JudgmentIn(BaseModel):
    target_type: Literal["chunk", "document", "section"]
    chunk_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    section_match: str | None = Field(None, max_length=300)
    grade: int = Field(1, ge=0, le=3)


class QueryIn(BaseModel):
    query_text: str = Field(min_length=1, max_length=1000)
    language: str | None = Field(None, max_length=16)
    category: str | None = Field(None, max_length=60)
    expected_document_ids: list[uuid.UUID] = Field(default_factory=list)
    expected_chunk_ids: list[uuid.UUID] = Field(default_factory=list)
    judgments: list[JudgmentIn] = Field(default_factory=list, max_length=100)
    notes: str | None = Field(None, max_length=1000)


class DatasetIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(None, max_length=2000)
    kb_id: uuid.UUID | None = None
    is_synthetic: bool = False
    queries: list[QueryIn] = Field(default_factory=list, max_length=500)


class RunIn(BaseModel):
    methods: list[Literal["vector", "keyword", "hybrid"]] = Field(default_factory=lambda: ["vector", "keyword", "hybrid"], min_length=1)
    k: int = Field(10, ge=1, le=50)
    kb_ids: list[uuid.UUID] = Field(default_factory=list)
    chunk_set_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    vector_candidates: int = Field(30, ge=1, le=200)
    keyword_candidates: int = Field(30, ge=1, le=200)


def _add_query(ctx: RequestCtx, ds: EvaluationDataset, q: QueryIn) -> EvaluationQuery:
    row = EvaluationQuery(org_id=ctx.org_id, dataset_id=ds.id, query_text=q.query_text, language=q.language, category=q.category,
                          expected_document_ids=q.expected_document_ids, expected_chunk_ids=q.expected_chunk_ids, notes=q.notes,
                          created_by=ctx.user_id)
    ctx.db.add(row)
    ctx.db.flush()
    for j in q.judgments:
        if j.target_type == "section" and not (j.document_id and j.section_match):
            raise bad_request("invalid_judgment", "Section judgments need document_id and section_match")
        ctx.db.add(RelevanceJudgment(org_id=ctx.org_id, query_id=row.id, target_type=j.target_type, chunk_id=j.chunk_id,
                                     document_id=j.document_id, section_match=j.section_match, grade=j.grade, source="manual",
                                     judged_by=ctx.user_id))
    return row


def _ds_out(ctx: RequestCtx, ds: EvaluationDataset) -> dict:
    n = ctx.db.scalar(select(func.count()).select_from(EvaluationQuery).where(EvaluationQuery.dataset_id == ds.id))
    last = ctx.db.scalars(select(EvaluationRun).where(EvaluationRun.dataset_id == ds.id)
                          .order_by(EvaluationRun.started_at.desc()).limit(3)).all()
    return {"id": ds.id, "name": ds.name, "description": ds.description, "kb_id": ds.kb_id, "is_synthetic": ds.is_synthetic,
            "query_count": n, "created_at": iso(ds.created_at),
            "recent_runs": [{"id": r.id, "method": r.method, "k": r.k, "status": r.status, "metrics": r.metrics,
                             "started_at": iso(r.started_at)} for r in last]}


@router.get("", summary="Evaluation datasets")
def list_datasets(ctx: RequestCtx = Depends(require("search.execute"))) -> list[dict]:
    return [_ds_out(ctx, d) for d in ctx.db.scalars(select(EvaluationDataset).order_by(EvaluationDataset.name)).all()]


@router.post("", status_code=201, summary="Create an evaluation dataset with queries and judgments")
def create_dataset(body: DatasetIn, ctx: RequestCtx = Depends(require("evaluation.manage"))) -> dict:
    if body.kb_id:
        get_kb(ctx, body.kb_id)

    def run() -> dict:
        if ctx.db.scalar(select(EvaluationDataset.id).where(EvaluationDataset.name == body.name)):
            raise bad_request("duplicate_name", "A dataset with this name already exists")
        ds = EvaluationDataset(org_id=ctx.org_id, kb_id=body.kb_id, name=body.name, description=body.description,
                               is_synthetic=body.is_synthetic, created_by=ctx.user_id)
        ctx.db.add(ds)
        ctx.db.flush()
        for q in body.queries:
            _add_query(ctx, ds, q)
        ctx.audit("evaluation.create", "evaluation_dataset", ds.id, details={"queries": len(body.queries)})
        ctx.db.commit()
        return _ds_out(ctx, ds)

    return idempotent(ctx, "evaluation.create", body.model_dump(), run)


@router.get("/{dataset_id}", summary="Dataset with queries, judgments and runs")
def get_dataset(dataset_id: uuid.UUID, ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    ds = ctx.db.get(EvaluationDataset, dataset_id)
    if ds is None:
        raise not_found("Evaluation dataset")
    queries = ctx.db.scalars(select(EvaluationQuery).where(EvaluationQuery.dataset_id == ds.id).order_by(EvaluationQuery.created_at)).all()
    judg = ctx.db.scalars(select(RelevanceJudgment).where(RelevanceJudgment.query_id.in_([q.id for q in queries]))).all() if queries else []
    by_q: dict[uuid.UUID, list] = {}
    for j in judg:
        by_q.setdefault(j.query_id, []).append({"id": j.id, "target_type": j.target_type, "chunk_id": j.chunk_id,
                                                "document_id": j.document_id, "section_match": j.section_match, "grade": j.grade,
                                                "source": j.source})
    runs = ctx.db.scalars(select(EvaluationRun).where(EvaluationRun.dataset_id == ds.id).order_by(EvaluationRun.started_at.desc()).limit(30)).all()
    return {**_ds_out(ctx, ds),
            "queries": [{"id": q.id, "query_text": q.query_text, "language": q.language, "category": q.category,
                         "expected_document_ids": q.expected_document_ids, "expected_chunk_ids": q.expected_chunk_ids,
                         "notes": q.notes, "judgments": by_q.get(q.id, [])} for q in queries],
            "runs": [_run_out(r, include_per_query=False) for r in runs]}


@router.post("/{dataset_id}/queries", status_code=201, summary="Add a query to a dataset")
def add_query(dataset_id: uuid.UUID, body: QueryIn, ctx: RequestCtx = Depends(require("evaluation.manage"))) -> dict:
    ds = ctx.db.get(EvaluationDataset, dataset_id)
    if ds is None:
        raise not_found("Evaluation dataset")
    q = _add_query(ctx, ds, body)
    ctx.db.commit()
    return {"id": q.id}


def _judgments_for(q: EvaluationQuery, rows: list[RelevanceJudgment]) -> list[Judgment]:
    out = [Judgment(target_type=j.target_type, grade=j.grade, chunk_id=str(j.chunk_id) if j.chunk_id else None,
                    document_id=str(j.document_id) if j.document_id else None, section_match=j.section_match) for j in rows]
    have = {(j.target_type, j.chunk_id or j.document_id) for j in out}
    for cid in q.expected_chunk_ids or []:
        if ("chunk", str(cid)) not in have:
            out.append(Judgment("chunk", 1, chunk_id=str(cid)))
    for did in q.expected_document_ids or []:
        if ("document", str(did)) not in have and not any(j.document_id == str(did) for j in out):
            out.append(Judgment("document", 1, document_id=str(did)))
    return out


def index_coverage(ctx: RequestCtx, kb_ids: list[uuid.UUID]) -> dict:
    p: dict = {}
    where = "d.deleted_at IS NULL"
    if kb_ids:
        where += " AND d.kb_id = ANY(:kb)"
        p["kb"] = kb_ids
    r = ctx.db.execute(text(f"""
        SELECT count(DISTINCT d.id) AS documents,
               count(DISTINCT d.id) FILTER (WHERE d.status = 'indexed') AS indexed_documents,
               count(c.id) FILTER (WHERE c.chunk_role <> 'parent' AND s.status = 'published') AS published_set_chunks,
               count(c.id) FILTER (WHERE c.chunk_role <> 'parent' AND c.published_revision_id IS NOT NULL) AS searchable_chunks
        FROM documents d
        LEFT JOIN chunk_sets s ON s.document_id = d.id AND s.status = 'published'
        LEFT JOIN document_chunks c ON c.chunk_set_id = s.id
        WHERE {where}"""), p).one()
    docs, idx = r.documents or 0, r.indexed_documents or 0
    return {"documents": docs, "indexed_documents": idx, "document_coverage_pct": round(100 * idx / docs, 1) if docs else 0.0,
            "published_set_chunks": r.published_set_chunks, "searchable_chunks": r.searchable_chunks,
            "chunk_coverage_pct": round(100 * r.searchable_chunks / r.published_set_chunks, 1) if r.published_set_chunks else 0.0}


@router.post("/{dataset_id}/run", summary="Run the dataset against one or more retrieval methods")
def run_evaluation(dataset_id: uuid.UUID, body: RunIn, ctx: RequestCtx = Depends(require("evaluation.manage", "search.execute"))) -> dict:
    ds = ctx.db.get(EvaluationDataset, dataset_id)
    if ds is None:
        raise not_found("Evaluation dataset")
    queries = ctx.db.scalars(select(EvaluationQuery).where(EvaluationQuery.dataset_id == ds.id).order_by(EvaluationQuery.created_at)
                             .limit(MAX_QUERIES_PER_RUN)).all()
    if not queries:
        raise bad_request("empty_dataset", "The dataset has no queries")
    judg = ctx.db.scalars(select(RelevanceJudgment).where(RelevanceJudgment.query_id.in_([q.id for q in queries]))).all()
    by_q: dict[uuid.UUID, list[RelevanceJudgment]] = {}
    for j in judg:
        by_q.setdefault(j.query_id, []).append(j)
    kb_ids = body.kb_ids or ([ds.kb_id] if ds.kb_id else [])
    coverage = index_coverage(ctx, kb_ids)
    out_runs = []
    for method in dict.fromkeys(body.methods):
        er = EvaluationRun(org_id=ctx.org_id, dataset_id=ds.id, method=method, k=body.k, created_by=ctx.user_id,
                           params={"kb_ids": [str(x) for x in kb_ids], "chunk_set_ids": [str(x) for x in body.chunk_set_ids],
                                   "vector_candidates": body.vector_candidates, "keyword_candidates": body.keyword_candidates},
                           index_coverage=coverage)
        ctx.db.add(er)
        ctx.db.flush()
        per_query = []
        for q in queries:
            req = SearchRequest(query=q.query_text, kb_ids=kb_ids, top_k=body.k, chunk_set_ids=body.chunk_set_ids,
                                vector_candidates=body.vector_candidates, keyword_candidates=body.keyword_candidates)
            res = run_search(ctx, req, method, evaluation_run_id=er.id, record=True)
            metrics = evaluate_query(res["results"], _judgments_for(q, by_q.get(q.id, [])), body.k)
            per_query.append({"query_id": str(q.id), "query": q.query_text, "language": q.language, "category": q.category,
                              "latency_ms": res["timings"]["total_ms"], **metrics,
                              "top_results": [{"rank": r["rank"], "document_title": r["document_title"],
                                               "heading": " > ".join(r["heading_path"] or []), "chunk_id": str(r["chunk_id"])}
                                              for r in res["results"][:3]]})
        er.per_query, er.metrics = per_query, aggregate(per_query)
        by_lang: dict[str, list] = {}
        for pq in per_query:
            by_lang.setdefault(pq.get("language") or "unknown", []).append(pq)
        er.metrics = {**er.metrics, "by_language": {k: aggregate(v) for k, v in by_lang.items()}}
        er.status, er.finished_at = "succeeded", utcnow()
        out_runs.append(_run_out(er))
    ctx.audit("evaluation.run", "evaluation_dataset", ds.id, details={"methods": body.methods, "queries": len(queries)})
    ctx.db.commit()
    return {"dataset_id": ds.id, "index_coverage": coverage, "runs": out_runs,
            "note": "Metrics are measured on this dataset only. Synthetic data does not represent production quality."
            if ds.is_synthetic else "Metrics are measured on this dataset only."}


def _run_out(r: EvaluationRun, include_per_query: bool = True) -> dict:
    out = {"id": r.id, "dataset_id": r.dataset_id, "method": r.method, "k": r.k, "status": r.status, "metrics": r.metrics,
           "index_coverage": r.index_coverage, "params": r.params, "started_at": iso(r.started_at), "finished_at": iso(r.finished_at)}
    if include_per_query:
        out["per_query"] = r.per_query
    return out


@router.get("/runs/{run_id}", summary="Evaluation run with per-query metrics")
def get_run(run_id: uuid.UUID, ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    r = ctx.db.get(EvaluationRun, run_id)
    if r is None:
        raise not_found("Evaluation run")
    return _run_out(r)
