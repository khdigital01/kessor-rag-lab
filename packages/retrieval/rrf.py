"""Reciprocal Rank Fusion (Cormack, Clarke & Buettcher, 2009)."""
from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass, field


@dataclass
class FusedItem:
    item_id: Hashable
    score: float
    ranks: dict[str, int] = field(default_factory=dict)            # 1-based rank in each list that contains the item
    contributions: dict[str, float] = field(default_factory=dict)  # w / (k + rank) per list


def fuse(rankings: dict[str, list[Hashable]], k: int = 60, weights: dict[str, float] | None = None) -> list[FusedItem]:
    """score(d) = sum_m w_m / (k + rank_m(d)), ranks starting at 1.

    A list that does not contain d contributes 0. Each id is counted once per list (first
    occurrence), so duplicated ids cannot inflate a score. Ties are broken deterministically:
    higher score, then better (lower) best individual rank, then the id's string form.
    """
    if k < 0:
        raise ValueError("k must be non-negative")
    weights = weights or {}
    items: dict[Hashable, FusedItem] = {}
    for method, ids in rankings.items():
        w = weights.get(method, 1.0)
        for rank, item_id in enumerate(ids, start=1):
            item = items.setdefault(item_id, FusedItem(item_id, 0.0))
            if method in item.ranks:
                continue
            item.ranks[method] = rank
            item.contributions[method] = w / (k + rank)
            item.score += item.contributions[method]
    return sorted(items.values(), key=lambda it: (-it.score, min(it.ranks.values()), str(it.item_id)))


def reciprocal_rank_fusion(
    rankings: dict[str, list[Hashable]], k: int = 60, weights: dict[str, float] | None = None
) -> list[tuple[Hashable, float]]:
    """(id, score) pairs in fused order. See `fuse` for the formula and tie-breaking."""
    return [(it.item_id, it.score) for it in fuse(rankings, k, weights)]
