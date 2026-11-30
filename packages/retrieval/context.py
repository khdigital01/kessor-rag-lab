"""Context package preview: the "prompt with embedded data" step of the reference RAG flow.

Phase 1 only assembles and displays the context a future LLM would receive. Nothing is sent to
any model. This is the integration point for Phase 2 (`PromptContextBuilder` output is the
input of a future local LLM adapter).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shared.tokenizer import TokenCounter

SYSTEM_TEMPLATE = (
    "You are a support knowledge assistant. Answer only from the numbered sources. "
    "Cite sources as [n]. If the sources do not contain the answer, say that you do not know."
)


@dataclass
class ContextSource:
    number: int
    chunk_id: str
    document_id: str
    title: str
    heading: str | None
    page: int | None
    content: str
    tokens: int


def build_context_package(query: str, results: list[dict[str, Any]], counter: TokenCounter, budget_tokens: int = 3000) -> dict[str, Any]:
    sources: list[ContextSource] = []
    used = counter.count(SYSTEM_TEMPLATE) + counter.count(query) + 16
    truncated = False
    for r in results:
        content = r["content"]
        tokens = counter.count(content)
        if used + tokens > budget_tokens:
            truncated = True
            break
        used += tokens + 12
        sources.append(ContextSource(
            number=len(sources) + 1,
            chunk_id=str(r["chunk_id"]),
            document_id=str(r["document_id"]),
            title=r.get("document_title") or "Untitled",
            heading=" > ".join(r.get("heading_path") or []) or r.get("heading"),
            page=r.get("source_page"),
            content=content,
            tokens=tokens,
        ))
    blocks = []
    for s in sources:
        loc = f" - {s.heading}" if s.heading else ""
        page = f" (page {s.page})" if s.page else ""
        blocks.append(f"[{s.number}] {s.title}{loc}{page}\n{s.content}")
    prompt = f"{SYSTEM_TEMPLATE}\n\nQuestion: {query}\n\nSources:\n" + "\n\n".join(blocks)
    return {
        "prompt_preview": prompt,
        "sources": [s.__dict__ for s in sources],
        "token_count": counter.count(prompt),
        "budget_tokens": budget_tokens,
        "truncated": truncated,
        "llm_connected": False,
        "note": "Phase 1 preview. This context is not sent to any language model.",
    }
