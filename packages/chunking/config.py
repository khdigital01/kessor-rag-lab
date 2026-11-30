"""Chunking configuration and validation."""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any

# Tokens reserved for the contextual prefix (document title + section path) and special tokens.
PREFIX_TOKEN_BUDGET = 128
MODEL_MAX_TOKENS = 8192

STRATEGY_INFO: dict[str, dict[str, Any]] = {
    "heading_recursive": {
        "label": "Heading-aware recursive",
        "description": "Splits at headings first, groups small subsections under the same topic, and splits "
        "oversized sections recursively (paragraph, sentence, Khmer punctuation, whitespace). Default.",
        "default": True,
    },
    "recursive": {
        "label": "Recursive",
        "description": "LangChain RecursiveCharacterTextSplitter measured in BGE-M3 tokens, preferring paragraph, "
        "line, sentence and Khmer sentence boundaries.",
    },
    "fixed_token": {
        "label": "Fixed token",
        "description": "Fixed windows of N tokens with an overlap, cut on exact tokenizer offsets.",
    },
    "heading": {
        "label": "Heading-based",
        "description": "One chunk per heading section with its heading path; oversized sections are split recursively.",
    },
    "paragraph": {
        "label": "Paragraph-based",
        "description": "Keeps paragraphs whole, merges short paragraphs and splits only oversized ones.",
    },
    "ticket": {
        "label": "Structured ticket",
        "description": "One knowledge unit per support ticket (product, problem, symptoms, error codes, "
        "troubleshooting, root cause, resolution). Long tickets split into related chunks that repeat the header.",
    },
    "table": {
        "label": "Table-aware",
        "description": "Groups whole rows, repeats column headers in every chunk, records sheet and row numbers.",
    },
    "parent_child": {
        "label": "Parent-child",
        "description": "Large parent sections for context and small searchable child chunks linked to them.",
    },
    "semantic": {
        "label": "Semantic (experimental)",
        "description": "Splits where adjacent sentence embeddings diverge, using the local BGE-M3 service. No LLM.",
        "experimental": True,
        "requires_embeddings": True,
    },
}


class ChunkingConfigError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass
class ChunkingConfig:
    strategy: str = "heading_recursive"
    chunk_size: int = 500
    chunk_overlap: int = 80
    min_chunk_size: int = 40
    preserve_headings: bool = True
    preserve_paragraphs: bool = True
    preserve_table_headers: bool = True
    include_document_title: bool = True
    include_section_title: bool = True
    remove_empty: bool = True
    detect_duplicates: bool = True
    near_duplicate_threshold: float = 0.9
    parent_chunk_size: int = 1500
    child_chunk_size: int = 250
    rows_per_chunk: int | None = None
    semantic_breakpoint_percentile: float = 90.0
    tokenizer: str = "bge-m3"

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ChunkingConfig:
        data = data or {}
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def validate(self, model_max_tokens: int = MODEL_MAX_TOKENS) -> None:
        e: list[str] = []
        if self.strategy not in STRATEGY_INFO:
            e.append(f"Unknown strategy '{self.strategy}'")
        if self.chunk_size <= 0:
            e.append("Chunk size must be positive")
        if self.chunk_overlap < 0:
            e.append("Overlap cannot be negative")
        if self.chunk_size > 0 and self.chunk_overlap >= self.chunk_size:
            e.append("Overlap must be smaller than chunk size")
        limit = model_max_tokens - PREFIX_TOKEN_BUDGET
        if self.chunk_size > limit:
            e.append(f"Chunk size must be at most {limit} tokens (embedding model limit {model_max_tokens})")
        if self.min_chunk_size < 0:
            e.append("Minimum chunk size cannot be negative")
        if self.chunk_size > 0 and self.min_chunk_size >= self.chunk_size:
            e.append("Minimum chunk size must be smaller than chunk size")
        if self.strategy == "parent_child":
            if self.child_chunk_size <= 0 or self.parent_chunk_size <= 0:
                e.append("Parent and child chunk sizes must be positive")
            elif self.child_chunk_size >= self.parent_chunk_size:
                e.append("Child chunk size must be smaller than parent chunk size")
            if self.parent_chunk_size > limit:
                e.append(f"Parent chunk size must be at most {limit} tokens")
            if self.chunk_overlap >= self.child_chunk_size:
                e.append("Overlap must be smaller than the child chunk size")
        if self.rows_per_chunk is not None and self.rows_per_chunk <= 0:
            e.append("Rows per chunk must be positive")
        if not 50 <= self.semantic_breakpoint_percentile <= 99:
            e.append("Semantic breakpoint percentile must be between 50 and 99")
        if not 0.5 <= self.near_duplicate_threshold <= 1.0:
            e.append("Near-duplicate threshold must be between 0.5 and 1.0")
        if e:
            raise ChunkingConfigError(e)
