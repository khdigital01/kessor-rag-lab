"""Reciprocal Rank Fusion (Cormack, Clarke & Buettcher, 2009)."""
from __future__ import annotations

from collections.abc import Hashable


def reciprocal_rank_fusion(
    rankings: dict[str, list[Hashable]], k: int = 60, weights: dict[str, float] | None = None
) -> list[tuple[Hashable, float]]:
    """score(d) = sum_m w_m / (k + rank_m(d)), ranks starting at 1. Ties keep first-seen order."""
    weights = weights or {}
    scores: dict[Hashable, float] = {}
    order: dict[Hashable, int] = {}
    for method, ids in rankings.items():
        w = weights.get(method, 1.0)
        for rank, doc_id in enumerate(ids, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + w / (k + rank)
            order.setdefault(doc_id, len(order))
    return sorted(scores.items(), key=lambda kv: (-kv[1], order[kv[0]]))
