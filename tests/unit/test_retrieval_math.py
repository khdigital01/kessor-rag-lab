"""Reciprocal Rank Fusion and evaluation metrics."""
from __future__ import annotations

import math

from retrieval.evaluation import Judgment, aggregate, evaluate_query
from retrieval.rrf import reciprocal_rank_fusion


def test_rrf_rewards_agreement():
    fused = reciprocal_rank_fusion({"vector": ["a", "b", "c"], "keyword": ["b", "d", "a"]}, k=60)
    order = [d for d, _ in fused]
    assert order[0] in ("a", "b") and set(order) == {"a", "b", "c", "d"}
    scores = dict(fused)
    assert math.isclose(scores["b"], 1 / 62 + 1 / 61)
    assert scores["a"] > scores["c"] and scores["b"] > scores["d"]


def test_rrf_weights():
    fused = dict(reciprocal_rank_fusion({"v": ["x"], "k": ["y"]}, k=60, weights={"v": 2.0, "k": 1.0}))
    assert fused["x"] > fused["y"]


def r(chunk, doc="d1", path=None):
    return {"chunk_id": chunk, "document_id": doc, "heading_path": path or [], "heading": (path or [None])[-1]}


def test_metrics_with_section_and_chunk_judgments():
    results = [r("c1", path=["Guide", "DNS"]), r("c2", path=["Guide", "SSH Connection Failure"]), r("c3", doc="d2")]
    judg = [Judgment("section", 3, document_id="d1", section_match="SSH"), Judgment("chunk", 1, chunk_id="c3")]
    m = evaluate_query(results, judg, k=3)
    assert m["first_relevant_rank"] == 2
    assert m["reciprocal_rank"] == 0.5
    assert m["precision_at_k"] == round(2 / 3, 4)
    assert m["recall_at_k"] == 1.0
    ideal = (2**3 - 1) / math.log2(2) + (2**1 - 1) / math.log2(3)
    dcg = (2**3 - 1) / math.log2(3) + (2**1 - 1) / math.log2(4)
    assert math.isclose(m["ndcg_at_k"], round(dcg / ideal, 4))


def test_target_counted_once_in_dcg():
    results = [r("a", path=["SSH"]), r("b", path=["SSH"])]
    m = evaluate_query(results, [Judgment("section", 2, document_id="d1", section_match="SSH")], k=2)
    assert m["ndcg_at_k"] == 1.0 and m["precision_at_k"] == 1.0


def test_merged_sections_are_matched():
    res = [{"chunk_id": "x", "document_id": "d1", "heading_path": ["Guide", "Subnets"], "sections": ["Subnets", "Route conflicts"]}]
    m = evaluate_query(res, [Judgment("section", 3, document_id="d1", section_match="Route conflicts")], k=1)
    assert m["reciprocal_rank"] == 1.0


def test_aggregate():
    agg = aggregate([{"precision_at_k": 1.0, "recall_at_k": 1.0, "reciprocal_rank": 1.0, "ndcg_at_k": 1.0, "latency_ms": 10, "relevant_targets": 1},
                     {"precision_at_k": 0.0, "recall_at_k": 0.0, "reciprocal_rank": 0.0, "ndcg_at_k": 0.0, "latency_ms": 30, "relevant_targets": 1}])
    assert agg["mrr"] == 0.5 and agg["latency_ms_mean"] == 20.0 and agg["queries"] == 2
