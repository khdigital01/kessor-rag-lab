"""Retrieval evaluation metrics (no LLM): Precision@k, Recall@k, MRR, nDCG@k.

Judgments can target a chunk, a whole document, or a section of a document (matched against
the chunk heading path). Section/document targets survive re-chunking, chunk targets do not.
Each judged target contributes gain at most once (the first result that matches it).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


@dataclass
class Judgment:
    target_type: str  # chunk | document | section
    grade: int
    chunk_id: str | None = None
    document_id: str | None = None
    section_match: str | None = None

    def key(self) -> str:
        return f"{self.target_type}:{self.chunk_id or ''}:{self.document_id or ''}:{(self.section_match or '').lower()}"

    def matches(self, r: dict[str, Any]) -> bool:
        if self.target_type == "chunk":
            return str(r.get("chunk_id")) == self.chunk_id
        if self.target_type == "document":
            return str(r.get("document_id")) == self.document_id
        if self.target_type == "section":
            if str(r.get("document_id")) != self.document_id:
                return False
            sections = (r.get("chunk_metadata") or {}).get("sections") or r.get("sections") or []
            hay = " > ".join(r.get("heading_path") or []) + " " + (r.get("heading") or "") + " " + " | ".join(sections)
            return (self.section_match or "").lower() in hay.lower()
        return False


def judge(results: list[dict[str, Any]], judgments: list[Judgment]) -> list[tuple[int, str | None]]:
    """For each result: (grade, matched target key or None)."""
    out = []
    for r in results:
        best, best_key = 0, None
        for j in judgments:
            if j.matches(r) and j.grade > best:
                best, best_key = j.grade, j.key()
        out.append((best, best_key))
    return out


def evaluate_query(results: list[dict[str, Any]], judgments: list[Judgment], k: int) -> dict[str, Any]:
    top = results[:k]
    graded = judge(top, judgments)
    relevant_targets = {j.key(): j.grade for j in judgments if j.grade > 0}
    hits = [g for g, _ in graded if g > 0]
    precision = len(hits) / k if k else 0.0
    found = {key for g, key in graded if g > 0 and key}
    recall = len(found) / len(relevant_targets) if relevant_targets else None
    rr = 0.0
    for i, (g, _) in enumerate(graded, start=1):
        if g > 0:
            rr = 1.0 / i
            break
    dcg, credited = 0.0, set()
    for i, (g, key) in enumerate(graded, start=1):
        if g > 0 and key not in credited:
            dcg += (2**g - 1) / math.log2(i + 1)
            credited.add(key)
    ideal = sorted(relevant_targets.values(), reverse=True)[:k]
    idcg = sum((2**g - 1) / math.log2(i + 1) for i, g in enumerate(ideal, start=1))
    ndcg = dcg / idcg if idcg > 0 else None
    return {
        "precision_at_k": round(precision, 4),
        "recall_at_k": round(recall, 4) if recall is not None else None,
        "reciprocal_rank": round(rr, 4),
        "ndcg_at_k": round(ndcg, 4) if ndcg is not None else None,
        "relevant_retrieved": len(hits),
        "relevant_targets": len(relevant_targets),
        "first_relevant_rank": next((i for i, (g, _) in enumerate(graded, start=1) if g > 0), None),
    }


def aggregate(per_query: list[dict[str, Any]]) -> dict[str, Any]:
    def mean(key: str) -> float | None:
        vals = [q[key] for q in per_query if q.get(key) is not None]
        return round(sum(vals) / len(vals), 4) if vals else None

    lat = sorted(q["latency_ms"] for q in per_query if q.get("latency_ms") is not None)
    return {
        "queries": len(per_query),
        "precision_at_k": mean("precision_at_k"),
        "recall_at_k": mean("recall_at_k"),
        "mrr": mean("reciprocal_rank"),
        "ndcg_at_k": mean("ndcg_at_k"),
        "latency_ms_mean": round(sum(lat) / len(lat), 1) if lat else None,
        "latency_ms_p95": lat[min(len(lat) - 1, math.ceil(0.95 * len(lat)) - 1)] if lat else None,
        "queries_without_judgments": sum(1 for q in per_query if q.get("relevant_targets") == 0),
    }
