"""Chunking strategies. Every strategy returns ChunkDraft objects whose `start`/`end` are
character offsets into ExtractedDocument.text, so the Chunking Studio can highlight the exact
source region. Token lengths always come from the BGE-M3 tokenizer."""
from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import regex
from langchain_text_splitters import RecursiveCharacterTextSplitter

from shared.extracted import Block, ExtractedDocument
from shared.tokenizer import TokenCounter

from .config import ChunkingConfig

SEPARATORS = ["\n\n", "\n", "។ ", "។", "៕", ". ", "? ", "! ", "; ", ": ", ", ", " ", "​", ""]
SENTENCE_RE = regex.compile(r"[^.!?។៕\n]+(?:[.!?។៕]+|\n+|$)")

EmbedFn = Callable[[list[str]], list[list[float]]]


@dataclass
class ChunkDraft:
    content: str
    start: int | None
    end: int | None
    heading_path: list[str] = field(default_factory=list)
    role: str = "standard"
    parent_index: int | None = None
    page: int | None = None
    page_end: int | None = None
    section: str | None = None
    token_count: int = 0
    char_count: int = 0
    context_prefix: str = ""
    embed_tokens: int = 0
    duplicate_of: int | None = None
    duplicate_kind: str | None = None
    sensitive: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def heading(self) -> str | None:
        return self.heading_path[-1] if self.heading_path else None


@dataclass
class ChunkContext:
    counter: TokenCounter
    embed: EmbedFn | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class Segment:
    start: int
    end: int
    heading_path: list[str]
    level: int
    sheet: str | None = None


# ------------------------------------------------------------------ helpers
def recursive_split(text: str, base: int, size: int, overlap: int, ctx: ChunkContext) -> list[tuple[str, int, int]]:
    """Split `text` (located at `base` in the document) into token-bounded pieces with offsets."""
    if not text.strip():
        return []
    if ctx.counter.count(text) <= size:
        lead = len(text) - len(text.lstrip())
        t = text.strip()
        return [(t, base + lead, base + lead + len(t))]
    splitter = RecursiveCharacterTextSplitter(
        separators=SEPARATORS,
        keep_separator="end",
        chunk_size=size,
        chunk_overlap=overlap,
        length_function=ctx.counter.count,
        strip_whitespace=True,
        is_separator_regex=False,
    )
    out: list[tuple[str, int, int]] = []
    cursor = 0
    for piece in splitter.split_text(text):
        pos = text.find(piece, cursor)
        if pos < 0:
            pos = text.find(piece)
        if pos < 0:
            ctx.warnings.append("A chunk could not be mapped to source offsets")
            out.append((piece, None, None))  # type: ignore[arg-type]
            continue
        out.append((piece, base + pos, base + pos + len(piece)))
        cursor = pos + 1
    return out


def segments(doc: ExtractedDocument) -> list[Segment]:
    """Leaf segments: from each heading to the next heading of any level (plus a preamble).
    Heading-only segments are merged into the following segment."""
    heads = [b for b in doc.blocks if b.type == "heading"]
    segs: list[Segment] = []
    if not heads:
        return [Segment(0, len(doc.text), [], 0)] if doc.text.strip() else []
    if heads[0].start > 0 and doc.text[: heads[0].start].strip():
        segs.append(Segment(0, heads[0].start, [], 0))
    for i, h in enumerate(heads):
        end = heads[i + 1].start if i + 1 < len(heads) else len(doc.text)
        segs.append(Segment(h.start, end, list(h.heading_path), h.level or 1, h.sheet))
    merged: list[Segment] = []
    carry_start: int | None = None
    carry_sheet: str | None = None
    for idx, s in enumerate(segs):
        body = doc.text[s.start : s.end].strip()
        heading_only = bool(s.heading_path) and body == s.heading_path[-1].strip()
        if heading_only and idx < len(segs) - 1:
            if carry_start is None:
                carry_start, carry_sheet = s.start, s.sheet
            continue
        start = carry_start if carry_start is not None else s.start
        merged.append(Segment(start, s.end, s.heading_path, s.level, s.sheet or carry_sheet))
        carry_start, carry_sheet = None, None
    return merged


def topic_level(doc: ExtractedDocument) -> int:
    levels = Counter(b.level or 1 for b in doc.blocks if b.type == "heading")
    for lvl in sorted(levels):
        if levels[lvl] >= 2:
            return lvl
    return 1


def common_prefix(paths: list[list[str]]) -> list[str]:
    if not paths:
        return []
    out = []
    for parts in zip(*paths):
        if all(p == parts[0] for p in parts):
            out.append(parts[0])
        else:
            break
    return out


def block_span_text(doc: ExtractedDocument, blocks: list[Block]) -> tuple[str, int, int]:
    s, e = blocks[0].start, blocks[-1].end
    return doc.text[s:e], s, e


# ------------------------------------------------------------------ strategies
class Strategy(ABC):
    key: str

    @abstractmethod
    def chunk(self, doc: ExtractedDocument, cfg: ChunkingConfig, ctx: ChunkContext) -> list[ChunkDraft]: ...


class RecursiveStrategy(Strategy):
    key = "recursive"

    def chunk(self, doc, cfg, ctx):
        return [
            ChunkDraft(content=t, start=s, end=e)
            for t, s, e in recursive_split(doc.text, 0, cfg.chunk_size, cfg.chunk_overlap, ctx)
        ]


class FixedTokenStrategy(Strategy):
    key = "fixed_token"

    def chunk(self, doc, cfg, ctx):
        offsets = ctx.counter.offsets(doc.text)
        if not offsets:
            return []
        step = cfg.chunk_size - cfg.chunk_overlap
        out = []
        for i in range(0, len(offsets), step):
            window = offsets[i : i + cfg.chunk_size]
            s, e = window[0][0], window[-1][1]
            text = doc.text[s:e]
            lead = len(text) - len(text.lstrip())
            text = text.strip()
            if text:
                out.append(ChunkDraft(content=text, start=s + lead, end=s + lead + len(text), metadata={"token_window": [i, i + len(window)]}))
            if i + cfg.chunk_size >= len(offsets):
                break
        return out


class HeadingStrategy(Strategy):
    """One chunk per heading section; oversized sections split recursively."""

    key = "heading"

    def chunk(self, doc, cfg, ctx):
        out = []
        for seg in segments(doc):
            text = doc.text[seg.start : seg.end]
            for t, s, e in recursive_split(text, seg.start, cfg.chunk_size, cfg.chunk_overlap, ctx):
                out.append(ChunkDraft(content=t, start=s, end=e, heading_path=seg.heading_path,
                                      section=seg.sheet, metadata={"section_level": seg.level}))
        return out


class HeadingRecursiveStrategy(Strategy):
    """Default: headings are hard boundaries between topics; small subsections of the same
    topic are packed together up to the chunk size; oversized sections split recursively."""

    key = "heading_recursive"

    def chunk(self, doc, cfg, ctx):
        segs = segments(doc)
        if not segs:
            return []
        tl = topic_level(doc)
        out: list[ChunkDraft] = []
        group: list[Segment] = []
        group_tokens = 0

        def key(seg: Segment) -> tuple[str, ...]:
            return tuple(seg.heading_path[:tl])

        def flush() -> None:
            nonlocal group, group_tokens
            if not group:
                return
            s, e = group[0].start, group[-1].end
            text = doc.text[s:e]
            path = common_prefix([g.heading_path for g in group]) if len(group) > 1 else group[0].heading_path
            # Every heading packed into this chunk is recorded so section-level judgments and the
            # Studio can still find a subsection that was merged into a larger chunk.
            for t, cs, ce in recursive_split(text, s, cfg.chunk_size, cfg.chunk_overlap, ctx):
                inside = [g.heading_path[-1] for g in group if g.heading_path and cs is not None
                          and g.start < (ce or g.end) and g.end > cs]
                out.append(ChunkDraft(content=t, start=cs, end=ce, heading_path=list(path), section=group[0].sheet,
                                      metadata={"sections_merged": len(group), "sections": inside}))
            group, group_tokens = [], 0

        for seg in segs:
            tokens = ctx.counter.count(doc.text[seg.start : seg.end])
            if group and (key(seg) != key(group[-1]) or group_tokens + tokens > cfg.chunk_size or tokens > cfg.chunk_size):
                flush()
            group.append(seg)
            group_tokens += tokens
            if tokens > cfg.chunk_size:
                flush()
        flush()
        return out


class ParagraphStrategy(Strategy):
    key = "paragraph"
    CONTENT_TYPES = {"paragraph", "list", "code", "table", "ticket"}

    def chunk(self, doc, cfg, ctx):
        out: list[ChunkDraft] = []
        cur: list[Block] = []
        cur_tokens = 0
        pending_heading: Block | None = None

        def flush() -> None:
            nonlocal cur, cur_tokens
            if cur:
                text, s, e = block_span_text(doc, cur)
                out.append(ChunkDraft(content=text.strip(), start=s, end=e, heading_path=list(cur[-1].heading_path),
                                      section=cur[0].sheet, metadata={"paragraphs": sum(b.type != "heading" for b in cur)}))
            cur, cur_tokens = [], 0

        for b in doc.blocks:
            if b.type == "heading":
                if cfg.preserve_headings:
                    flush()
                pending_heading = b
                continue
            if b.type not in self.CONTENT_TYPES:
                continue
            blocks = [pending_heading, b] if pending_heading is not None else [b]
            pending_heading = None
            tokens = ctx.counter.count(doc.text[blocks[0].start : blocks[-1].end])
            if tokens > cfg.chunk_size:
                flush()
                text, s, _ = block_span_text(doc, blocks)
                for t, cs, ce in recursive_split(text, s, cfg.chunk_size, cfg.chunk_overlap, ctx):
                    out.append(ChunkDraft(content=t, start=cs, end=ce, heading_path=list(b.heading_path), section=b.sheet,
                                          metadata={"split_paragraph": True}))
                continue
            if cur and cur_tokens + tokens > cfg.chunk_size:
                flush()
            cur.extend(blocks)
            cur_tokens += tokens
        if pending_heading is not None and not cur:
            cur = [pending_heading]
        flush()
        return out


class TicketStrategy(Strategy):
    key = "ticket"
    HEADER_FIELDS = ("product", "problem", "error_codes")
    BODY_FIELDS = ("symptoms", "troubleshooting", "root_cause", "resolution")
    LABELS = {"product": "Product", "problem": "Problem", "error_codes": "Error codes", "symptoms": "Symptoms",
              "troubleshooting": "Troubleshooting", "root_cause": "Root cause", "resolution": "Resolution"}

    def chunk(self, doc, cfg, ctx):
        tickets = [b for b in doc.blocks if b.type == "ticket"]
        if not tickets:
            ctx.warnings.append("No structured tickets found; used heading-aware recursive chunking instead")
            return HeadingRecursiveStrategy().chunk(doc, cfg, ctx)
        out: list[ChunkDraft] = []
        for b in tickets:
            fields = b.data.get("fields", {})
            tid = b.data.get("ticket_id")
            meta = {"ticket_id": tid, "product": fields.get("product"), "error_codes": fields.get("error_codes")}
            if ctx.counter.count(b.text) <= cfg.chunk_size:
                out.append(ChunkDraft(content=b.text, start=b.start, end=b.end, heading_path=[f"Ticket {tid}"],
                                      metadata={**meta, "ticket_part": 1, "ticket_parts": 1}))
                continue
            header_lines = [f"Ticket {tid}: {fields.get('title', '')}".rstrip(": ")]
            header_lines += [f"{self.LABELS[k]}: {fields[k]}" for k in self.HEADER_FIELDS if fields.get(k)]
            header = "\n".join(header_lines)
            budget = cfg.chunk_size - ctx.counter.count(header) - 4
            parts: list[str] = []
            current = ""
            for k in self.BODY_FIELDS:
                if not fields.get(k):
                    continue
                piece = f"{self.LABELS[k]}: {fields[k]}"
                if ctx.counter.count(piece) > budget:
                    if current:
                        parts.append(current)
                        current = ""
                    for t, _, _ in recursive_split(piece, 0, max(budget, 32), min(cfg.chunk_overlap, max(budget, 32) // 4), ctx):
                        parts.append(t)
                    continue
                candidate = f"{current}\n{piece}" if current else piece
                if ctx.counter.count(candidate) > budget and current:
                    parts.append(current)
                    current = piece
                else:
                    current = candidate
            if current:
                parts.append(current)
            parts = parts or [""]
            for i, p in enumerate(parts, start=1):
                out.append(ChunkDraft(content=f"{header}\n{p}".strip(), start=b.start, end=b.end, heading_path=[f"Ticket {tid}"],
                                      metadata={**meta, "ticket_part": i, "ticket_parts": len(parts), "synthesized": True}))
        return out


class TableStrategy(Strategy):
    key = "table"

    def chunk(self, doc, cfg, ctx):
        out: list[ChunkDraft] = []
        other: list[Block] = []

        def flush_other() -> None:
            nonlocal other
            content = [b for b in other if b.type != "heading"]
            if content:
                text, s, _ = block_span_text(doc, other)
                for t, cs, ce in recursive_split(text, s, cfg.chunk_size, cfg.chunk_overlap, ctx):
                    out.append(ChunkDraft(content=t, start=cs, end=ce, heading_path=list(other[-1].heading_path)))
            other = []

        for b in doc.blocks:
            if b.type != "table" or not b.data.get("header"):
                other.append(b)
                continue
            flush_other()
            out.extend(self._table_chunks(doc, b, cfg, ctx))
        flush_other()
        return out

    def _table_chunks(self, doc: ExtractedDocument, b: Block, cfg: ChunkingConfig, ctx: ChunkContext) -> list[ChunkDraft]:
        header = [str(h) for h in b.data["header"]]
        rows = b.data.get("rows", [])
        numbers = b.data.get("row_numbers") or list(range(1, len(rows) + 1))
        sheet = b.data.get("sheet") or b.sheet
        lines = b.text.split("\n")
        # Offsets of each rendered row line within the document text.
        line_starts, pos = [], b.start
        for ln in lines:
            line_starts.append(pos)
            pos += len(ln) + 1
        head = "\n".join(lines[:2])
        context = f"Sheet: {sheet}\n" if sheet else ""
        head_text = context + head if cfg.preserve_table_headers else context
        head_tokens = ctx.counter.count(head_text)
        out: list[ChunkDraft] = []
        group: list[int] = []
        group_tokens = head_tokens

        def emit(idx: list[int]) -> None:
            body = "\n".join(lines[2 + i] for i in idx)
            first, last = idx[0], idx[-1]
            out.append(ChunkDraft(
                content=f"{head_text}\n{body}".strip(),
                start=line_starts[2 + first],
                end=line_starts[2 + last] + len(lines[2 + last]),
                heading_path=list(b.heading_path),
                section=sheet,
                metadata={"sheet": sheet, "row_start": numbers[first], "row_end": numbers[last], "rows": len(idx),
                          "columns": header, "header_repeated": cfg.preserve_table_headers, "synthesized": True},
            ))

        for i in range(len(rows)):
            if 2 + i >= len(lines):
                break
            t = ctx.counter.count(lines[2 + i]) + 1
            limit_rows = cfg.rows_per_chunk and len(group) >= cfg.rows_per_chunk
            if group and (group_tokens + t > cfg.chunk_size or limit_rows):
                emit(group)
                group, group_tokens = [], head_tokens
            if head_tokens + t > cfg.chunk_size:  # a single huge row: split the row text, keep header
                for piece, _, _ in recursive_split(lines[2 + i], 0, max(cfg.chunk_size - head_tokens, 32), 0, ctx):
                    out.append(ChunkDraft(content=f"{head_text}\n{piece}", start=line_starts[2 + i],
                                          end=line_starts[2 + i] + len(lines[2 + i]), heading_path=list(b.heading_path),
                                          section=sheet, metadata={"sheet": sheet, "row_start": numbers[i], "row_end": numbers[i],
                                                                   "rows": 1, "split_row": True, "synthesized": True}))
                continue
            group.append(i)
            group_tokens += t
        if group:
            emit(group)
        return out


class ParentChildStrategy(Strategy):
    key = "parent_child"

    def chunk(self, doc, cfg, ctx):
        parent_cfg = ChunkingConfig(**{**cfg.to_dict(), "strategy": "heading_recursive",
                                       "chunk_size": cfg.parent_chunk_size, "chunk_overlap": 0})
        parents = HeadingRecursiveStrategy().chunk(doc, parent_cfg, ctx)
        out: list[ChunkDraft] = []
        overlap = min(cfg.chunk_overlap, cfg.child_chunk_size // 4)
        for p in parents:
            p.role = "parent"
            p_index = len(out)
            out.append(p)
            if p.start is None:
                continue
            for t, s, e in recursive_split(doc.text[p.start : p.end], p.start, cfg.child_chunk_size, overlap, ctx):
                out.append(ChunkDraft(content=t, start=s, end=e, heading_path=list(p.heading_path), role="child",
                                      parent_index=p_index, section=p.section))
        return out


class SemanticStrategy(Strategy):
    """Experimental: break where the cosine distance between adjacent sentence windows exceeds
    the configured percentile. Uses the local embedding service only."""

    key = "semantic"
    MAX_SENTENCES = 1500

    def chunk(self, doc, cfg, ctx):
        if ctx.embed is None:
            raise RuntimeError("Semantic chunking requires the local embedding service (rag-embedding)")
        spans = [(m.start(), m.end()) for m in SENTENCE_RE.finditer(doc.text) if m.group().strip()]
        if len(spans) > self.MAX_SENTENCES:
            raise RuntimeError(f"Semantic chunking supports up to {self.MAX_SENTENCES} sentences per document")
        if len(spans) < 3:
            return RecursiveStrategy().chunk(doc, cfg, ctx)
        sents = [doc.text[s:e].strip() for s, e in spans]
        windows = [" ".join(sents[max(0, i - 1) : i + 2]) for i in range(len(sents))]
        vecs: list[list[float]] = []
        for i in range(0, len(windows), 32):
            vecs.extend(ctx.embed(windows[i : i + 32]))
        dists = [1.0 - sum(a * b for a, b in zip(vecs[i], vecs[i + 1])) for i in range(len(vecs) - 1)]
        ordered = sorted(dists)
        threshold = ordered[min(len(ordered) - 1, math.floor(len(ordered) * cfg.semantic_breakpoint_percentile / 100))]
        groups: list[tuple[int, int]] = []
        start_i = 0
        for i, d in enumerate(dists):
            if d >= threshold:
                groups.append((start_i, i))
                start_i = i + 1
        groups.append((start_i, len(spans) - 1))
        out = []
        for a, z in groups:
            s, e = spans[a][0], spans[z][1]
            for t, cs, ce in recursive_split(doc.text[s:e], s, cfg.chunk_size, cfg.chunk_overlap, ctx):
                sec = doc.section_at(cs or 0)
                out.append(ChunkDraft(content=t, start=cs, end=ce, heading_path=list(sec.heading_path) if sec else [],
                                      metadata={"semantic_threshold": round(threshold, 4)}))
        return out


STRATEGIES: dict[str, Strategy] = {
    s.key: s
    for s in (
        HeadingRecursiveStrategy(), RecursiveStrategy(), FixedTokenStrategy(), HeadingStrategy(), ParagraphStrategy(),
        TicketStrategy(), TableStrategy(), ParentChildStrategy(), SemanticStrategy(),
    )
}
