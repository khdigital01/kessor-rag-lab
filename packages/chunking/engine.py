"""Chunking pipeline: strategy -> cleanup -> min-size merge -> context prefix -> token
validation -> duplicate detection -> sensitive flags -> statistics."""
from __future__ import annotations

import hashlib
import statistics
from dataclasses import dataclass, field
from typing import Any

from langchain_core.documents import Document as LCDocument

from shared.extracted import ExtractedDocument
from shared.text import normalized_for_duplicates
from shared.tokenizer import TokenCounter

from .config import MODEL_MAX_TOKENS, ChunkingConfig
from .strategies import STRATEGIES, ChunkContext, ChunkDraft, EmbedFn


@dataclass
class ChunkingResult:
    chunks: list[ChunkDraft]
    stats: dict[str, Any]
    config: ChunkingConfig
    warnings: list[str] = field(default_factory=list)

    def to_langchain_documents(self, base_metadata: dict[str, Any] | None = None) -> list[LCDocument]:
        meta = base_metadata or {}
        return [
            LCDocument(
                page_content=c.content,
                metadata={**meta, "chunk_index": i, "heading_path": c.heading_path, "page": c.page,
                          "start_index": c.start, "role": c.role, "parent_index": c.parent_index},
            )
            for i, c in enumerate(self.chunks)
        ]


def build_prefix(doc: ExtractedDocument, chunk: ChunkDraft, cfg: ChunkingConfig) -> str:
    parts = []
    if cfg.include_document_title and doc.title:
        parts.append(f"Document: {doc.title}")
    if cfg.include_section_title and chunk.heading_path:
        path = chunk.heading_path
        if doc.title and path and path[0] == doc.title and cfg.include_document_title:
            path = path[1:]
        if path:
            parts.append("Section: " + " > ".join(path))
    return "\n".join(parts)


def embedding_text(prefix: str, content: str) -> str:
    return f"{prefix}\n\n{content}" if prefix else content


def _merge_small(doc: ExtractedDocument, chunks: list[ChunkDraft], cfg: ChunkingConfig, counter: TokenCounter) -> list[ChunkDraft]:
    if cfg.min_chunk_size <= 0 or cfg.strategy in ("fixed_token", "ticket", "table"):
        return chunks
    out: list[ChunkDraft] = []
    for c in chunks:
        prev = out[-1] if out else None
        if (
            prev is not None
            and c.role == prev.role == "standard"
            and c.token_count < cfg.min_chunk_size
            and c.start is not None and prev.start is not None and prev.end is not None
            and c.start >= prev.start
            and c.heading_path == prev.heading_path  # never merge across sections or topics
            and not prev.metadata.get("synthesized") and not c.metadata.get("synthesized")
        ):
            text = doc.text[prev.start : max(prev.end, c.end or prev.end)].strip()
            tokens = counter.count(text)
            if tokens <= cfg.chunk_size:
                prev.content, prev.end, prev.token_count = text, max(prev.end, c.end or prev.end), tokens
                prev.metadata["merged_small"] = prev.metadata.get("merged_small", 0) + 1
                continue
        out.append(c)
    return out


def _shingles(text: str) -> set[str]:
    norm = normalized_for_duplicates(text)
    words = norm.split()
    if len(words) >= 8:
        return {" ".join(words[i : i + 3]) for i in range(len(words) - 2)}
    return {norm[i : i + 5] for i in range(max(1, len(norm) - 4))}


def detect_duplicates(chunks: list[ChunkDraft], threshold: float) -> None:
    seen: dict[str, int] = {}
    candidates = [i for i, c in enumerate(chunks) if c.role != "parent"]
    for i in candidates:
        h = hashlib.sha256(normalized_for_duplicates(chunks[i].content).encode()).hexdigest()
        if h in seen:
            chunks[i].duplicate_of, chunks[i].duplicate_kind = seen[h], "exact"
        else:
            seen[h] = i
    if len(candidates) > 3000:
        return
    sh = {i: _shingles(chunks[i].content) for i in candidates if chunks[i].duplicate_of is None}
    keys = list(sh)
    for a_pos, a in enumerate(keys):
        if chunks[a].duplicate_of is not None:
            continue
        for b in keys[a_pos + 1 :]:
            if chunks[b].duplicate_of is not None:
                continue
            sa, sb = sh[a], sh[b]
            if not sa or not sb:
                continue
            if min(len(sa), len(sb)) / max(len(sa), len(sb)) < threshold:
                continue
            jac = len(sa & sb) / len(sa | sb)
            if jac >= threshold:
                chunks[b].duplicate_of, chunks[b].duplicate_kind = a, "near"


def compute_stats(doc: ExtractedDocument, chunks: list[ChunkDraft], cfg: ChunkingConfig, original_tokens: int) -> dict[str, Any]:
    searchable = [c for c in chunks if c.role != "parent"]
    tokens = [c.token_count for c in searchable]
    spans = sorted((c.start, c.end) for c in searchable if c.start is not None and c.end is not None)
    overlap_chars = 0
    for (_s1, e1), (s2, e2) in zip(spans, spans[1:]):
        overlap_chars += max(0, min(e1, e2) - s2)
    covered, last_end = 0, -1
    for s, e in spans:
        if e > last_end:
            covered += e - max(s, last_end)
            last_end = e
    total_chars = sum(c.char_count for c in searchable) or 1
    bucket = max(25, round(cfg.chunk_size / 10 / 25) * 25)
    hist: dict[int, int] = {}
    for t in tokens:
        hist[t // bucket] = hist.get(t // bucket, 0) + 1
    return {
        "strategy": cfg.strategy,
        "chunk_size": cfg.chunk_size,
        "chunk_overlap": cfg.chunk_overlap,
        "original_tokens": original_tokens,
        "original_chars": len(doc.text),
        "total_chunks": len(searchable),
        "parent_chunks": len(chunks) - len(searchable),
        "avg_tokens": round(statistics.fmean(tokens), 1) if tokens else 0,
        "median_tokens": statistics.median(tokens) if tokens else 0,
        "min_tokens": min(tokens) if tokens else 0,
        "max_tokens": max(tokens) if tokens else 0,
        "total_chunk_tokens": sum(tokens),  # includes text repeated by overlap
        "overlap_token_excess": max(0, sum(tokens) - original_tokens),
        # One 1024-d BGE-M3 vector per searchable chunk: raw float32 = 1024 x 4 bytes; pgvector value = 4 x 1024 + 8.
        "vector_bytes_estimate": len(searchable) * 1024 * 4,
        "pgvector_bytes_estimate": len(searchable) * (4 * 1024 + 8),
        "overlap_chars": overlap_chars,
        "overlap_pct": round(100 * overlap_chars / total_chars, 2),
        "coverage_pct": round(100 * covered / max(1, len(doc.text)), 2),
        "exact_duplicates": sum(1 for c in searchable if c.duplicate_kind == "exact"),
        "near_duplicates": sum(1 for c in searchable if c.duplicate_kind == "near"),
        "duplicate_chunks": sum(1 for c in searchable if c.duplicate_of is not None),
        "below_min_chunks": sum(1 for c in searchable if c.token_count < cfg.min_chunk_size),
        "over_size_chunks": sum(1 for c in searchable if c.token_count > cfg.chunk_size),
        "sensitive_chunks": sum(1 for c in searchable if c.sensitive.get("total")),
        "histogram": [{"from": k * bucket, "to": (k + 1) * bucket, "count": v} for k, v in sorted(hist.items())],
    }


def run_chunking(
    doc: ExtractedDocument,
    cfg: ChunkingConfig,
    counter: TokenCounter,
    embed: EmbedFn | None = None,
    model_max_tokens: int = MODEL_MAX_TOKENS,
) -> ChunkingResult:
    cfg.validate(model_max_tokens)
    ctx = ChunkContext(counter=counter, embed=embed)
    drafts = STRATEGIES[cfg.strategy].chunk(doc, cfg, ctx)

    cleaned: list[ChunkDraft] = []
    index_map: dict[int, int] = {}
    for i, c in enumerate(drafts):
        c.content = c.content.strip()
        if cfg.remove_empty and not c.content:
            continue
        index_map[i] = len(cleaned)
        cleaned.append(c)
    for c in cleaned:
        if c.parent_index is not None:
            c.parent_index = index_map.get(c.parent_index)

    tokens = counter.count_many([c.content for c in cleaned])
    for c, t in zip(cleaned, tokens):
        c.token_count = t
    chunks = _merge_small(doc, cleaned, cfg, counter) if cfg.strategy != "parent_child" else cleaned

    spans = doc.metadata.get("sensitive_spans") or []
    for c in chunks:
        c.char_count = len(c.content)
        if c.start is not None:
            c.page = doc.page_at(c.start)
            c.page_end = doc.page_at(max(c.start, (c.end or c.start) - 1))
        if not c.section:
            c.section = c.heading_path[0] if c.heading_path else None
        c.context_prefix = build_prefix(doc, c, cfg)
        if spans and c.start is not None and c.end is not None:
            hits: dict[str, int] = {}
            for kind, s, e in spans:
                if s < c.end and e > c.start:
                    hits[kind] = hits.get(kind, 0) + 1
            if hits:
                c.sensitive = {"counts": hits, "total": sum(hits.values())}

    embed_tokens = counter.count_many([embedding_text(c.context_prefix, c.content) for c in chunks])
    over_limit = 0
    for c, t in zip(chunks, embed_tokens):
        c.embed_tokens = t + TokenCounter.SPECIAL_TOKENS
        if c.embed_tokens > model_max_tokens and c.role != "parent":
            over_limit += 1
    if over_limit:
        ctx.warnings.append(f"{over_limit} chunks exceed the embedding model limit of {model_max_tokens} tokens")

    if cfg.detect_duplicates:
        detect_duplicates(chunks, cfg.near_duplicate_threshold)

    original_tokens = counter.count(doc.text)
    stats = compute_stats(doc, chunks, cfg, original_tokens)
    stats["embedding_limit_violations"] = over_limit
    return ChunkingResult(chunks=chunks, stats=stats, config=cfg, warnings=ctx.warnings)
