"""LangChain retriever interface over the KESSOR RAG Lab search service (Phase 2 integration point).

Authorization stays in the application and database layers: the `search_fn` passed in must run
inside the caller's tenant session, so row-level security applies to every query.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever


class KnowledgeRetriever(BaseRetriever):
    search_fn: Callable[[str, str, int], list[dict[str, Any]]]
    method: str = "hybrid"
    k: int = 10

    def _get_relevant_documents(self, query: str, *, run_manager: CallbackManagerForRetrieverRun) -> list[Document]:
        docs = []
        for r in self.search_fn(query, self.method, self.k):
            docs.append(Document(
                page_content=r["content"],
                metadata={
                    "chunk_id": str(r["chunk_id"]),
                    "document_id": str(r["document_id"]),
                    "title": r.get("document_title"),
                    "heading_path": r.get("heading_path"),
                    "page": r.get("source_page"),
                    "vector_similarity": r.get("vector_similarity"),
                    "keyword_score": r.get("keyword_score"),
                    "hybrid_score": r.get("hybrid_score"),
                },
            ))
        return docs
