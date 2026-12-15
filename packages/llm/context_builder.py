"""Context Builder: choose which authorized chunks go into the prompt.

Input is the ranked, already-authorized retrieval result (row-level security filtered it in
the database), after gateway screening (redaction, injection flags). The builder
  * walks results in final-rank order,
  * drops near-duplicates and chunks mostly contained in an already selected chunk
    (overlapping chunk windows),
  * optionally drops chunks flagged for prompt injection,
  * keeps at most FINAL_TOP_K chunks and only while they fit the token budget, counting with
    the destination model's counting method (never the BGE-M3 tokenizer),
  * records every selected and excluded chunk with a reason,
  * decides whether the evidence is sufficient to ask a model at all.
It is independent of the provider: token counting is passed in as a function.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .prompt_builder import SourceBlock, render_source

_WORD = re.compile(r"\w+", re.U)
DUPLICATE_JACCARD = 0.8
CONTAINED_SHARE = 0.9


@dataclass
class Candidate:
    chunk_id: str
    document_id: str
    title: str
    page: int | None
    section: str | None
    classification: str
    text: str                                 # screened (redacted) text
    final_rank: int
    semantic_similarity: float | None = None
    keyword_rank: int | None = None
    exact_matches: int = 0
    injection: list[str] = field(default_factory=list)
    redactions: dict[str, int] = field(default_factory=dict)


@dataclass
class Selected:
    source_id: str
    candidate: Candidate
    tokens: int

    @property
    def block(self) -> SourceBlock:
        c = self.candidate
        return SourceBlock(self.source_id, c.title, c.page, c.section, c.text)


@dataclass
class ContextSelection:
    selected: list[Selected]
    excluded: list[dict[str, Any]]
    budget: dict[str, Any]
    evidence: dict[str, Any]


def _shingles(text: str, n: int = 5) -> set[tuple[str, ...]]:
    words = [w.lower() for w in _WORD.findall(text)]
    if len(words) < n:
        return {tuple(words)} if words else set()
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def _overlap(a: set, b: set) -> tuple[float, float]:
    if not a or not b:
        return 0.0, 0.0
    inter = len(a & b)
    return inter / len(a | b), inter / min(len(a), len(b))


def build_context(candidates: list[Candidate], *, final_top_k: int, available_tokens: int,
                  count_block: Callable[[str], int], min_similarity: float, injection_action: str = "flag") -> ContextSelection:
    selected: list[Selected] = []
    excluded: list[dict[str, Any]] = []
    shingles: list[set] = []
    used = 0
    for c in sorted(candidates, key=lambda x: x.final_rank):
        def skip(reason: str, **detail: Any) -> None:
            excluded.append({"chunk_id": c.chunk_id, "final_rank": c.final_rank, "reason": reason, **detail})  # noqa: B023

        if len(selected) >= final_top_k:
            skip("beyond_final_top_k", final_top_k=final_top_k)
            continue
        if not c.text.strip():
            skip("empty_after_redaction")
            continue
        if c.injection and injection_action == "exclude":
            skip("prompt_injection_suspected", patterns=c.injection)
            continue
        sh = _shingles(c.text)
        dup = None
        for s, other in zip(selected, shingles, strict=True):
            jac, contained = _overlap(sh, other)
            if jac >= DUPLICATE_JACCARD or contained >= CONTAINED_SHARE:
                dup = (s.source_id, round(jac, 3), round(contained, 3))
                break
        if dup:
            skip("duplicate_or_overlapping", of=dup[0], jaccard=dup[1], contained=dup[2])
            continue
        sid = f"S{len(selected) + 1}"
        tokens = count_block(render_source(SourceBlock(sid, c.title, c.page, c.section, c.text)))
        if used + tokens > available_tokens:
            skip("token_budget", tokens=tokens, remaining=available_tokens - used)
            continue
        used += tokens
        selected.append(Selected(sid, c, tokens))
        shingles.append(sh)

    sims = [s.candidate.semantic_similarity for s in selected if s.candidate.semantic_similarity is not None]
    best = max(sims) if sims else None
    if not selected:
        evidence = {"sufficient": False, "reason": "no authorized results were retrieved"}
    elif best is not None and best >= min_similarity:
        evidence = {"sufficient": True, "reason": f"best semantic similarity {best:.3f} >= {min_similarity}"}
    elif any(s.candidate.exact_matches for s in selected):
        evidence = {"sufficient": True, "reason": "exact identifier match in a selected source"}
    elif best is None and any(s.candidate.keyword_rank for s in selected):
        evidence = {"sufficient": True, "reason": "keyword matches (no semantic score in this search mode)"}
    else:
        evidence = {"sufficient": False, "reason": f"best semantic similarity {best:.3f} is below {min_similarity}"}
    evidence["best_semantic_similarity"] = round(best, 6) if best is not None else None
    evidence["threshold"] = min_similarity
    return ContextSelection(selected, excluded, {"available_tokens": available_tokens, "used_tokens": used}, evidence)
