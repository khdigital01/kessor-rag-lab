"""Request lifecycle after retrieval.

    retrieved (authorized) chunks
      -> security screening (redaction, prompt-injection flags)      gateway.screen_*
      -> context selection (dedupe, FINAL_TOP_K, token budget)       context_builder
      -> prompt construction (roles, isolated sources)               prompt_builder
      -> policy evaluation of the whole request                      gateway.decide
      -> final token-budget validation                               provider.count_tokens
      -> approved LLM request (only if allowed and evidence suffices)
      -> citation validation against the selected source IDs

`prepare` never contacts a model, so the prompt preview shows exactly the payload that
`generate` would send. Nothing here reads the database: the caller passes in results that
row-level security already filtered.
"""
from __future__ import annotations

import re
import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from typing import Any

from .context_builder import Candidate, ContextSelection, build_context
from .gateway import GatewayDecision, Screened, SecurityGateway
from .prompt_builder import SYSTEM_INSTRUCTIONS, build_messages
from .providers import LLMProvider, utf8_upper_bound
from .types import (
    DESTINATION_BY_MODE,
    MESSAGE_OVERHEAD_TOKENS,
    REQUEST_OVERHEAD_TOKENS,
    ChatMessage,
    GenerationRequest,
    GenerationResult,
    LLMError,
    Stage,
    TokenCount,
)

_CITE = re.compile(r"\[(S\d{1,3})\]")


class LLMConfigError(ValueError):
    pass


@dataclass
class PipelineConfig:
    final_top_k: int = 5
    max_context_tokens: int = 8192
    reserved_output_tokens: int = 1024
    min_evidence_similarity: float = 0.5
    injection_action: str = "flag"


@dataclass
class PrincipalView:
    user_id: str
    permissions: frozenset[str]
    clearance: int


@dataclass
class PreparedRequest:
    request_id: str
    mode: str
    destination: str
    question: Screened
    history: list[Screened]
    selection: ContextSelection
    messages: list[ChatMessage]
    decision: GatewayDecision
    token_check: dict[str, Any]
    provider: dict[str, Any] | None
    stages: list[Stage] = field(default_factory=list)

    @property
    def can_send(self) -> bool:
        return (self.destination != "none" and self.decision.allowed and self.selection.evidence["sufficient"]
                and self.token_check["within_budget"])

    def outbound_payload(self, model: str | None) -> dict[str, Any]:
        """The approved outbound payload exactly as it would be sent (after redaction)."""
        return GenerationRequest(self.messages, self.token_check["reserved_output_tokens"]).payload(model or "(not configured)")

    def sources(self) -> list[dict[str, Any]]:
        out = []
        for s in self.selection.selected:
            c = s.candidate
            out.append({"source_id": s.source_id, "chunk_id": c.chunk_id, "document_id": c.document_id, "title": c.title,
                        "page": c.page, "section": c.section, "classification": c.classification, "final_rank": c.final_rank,
                        "semantic_similarity": c.semantic_similarity, "keyword_rank": c.keyword_rank, "tokens": s.tokens,
                        "text": c.text, "redactions": c.redactions, "injection_flags": c.injection})
        return out


def _timed(stages: list[Stage], name: str):  # noqa: ANN202
    class _T:
        def __enter__(self):  # noqa: ANN204
            self.t0 = time.perf_counter()
            self.stage = Stage(name)
            return self.stage

        def __exit__(self, *exc):  # noqa: ANN204, ANN002
            self.stage.ms = (time.perf_counter() - self.t0) * 1000
            if exc[0] is not None and self.stage.status == "ok":
                self.stage.status = "error"
            stages.append(self.stage)
            return False

    return _T()


def _counter(provider: LLMProvider | None):  # noqa: ANN202
    if provider is not None:
        return provider.count_tokens
    return utf8_upper_bound


def prepare(*, question: str, results: list[dict[str, Any]], mode: str, provider: LLMProvider | None,
            gateway: SecurityGateway, cfg: PipelineConfig, principal: PrincipalView,
            history: list[ChatMessage] | None = None, request_id: str | None = None) -> PreparedRequest:
    """Build (but never send) the request for `mode`. `results` are API search results in final-rank order."""
    destination = DESTINATION_BY_MODE[mode]
    if provider is not None and provider.destination != destination:
        raise LLMConfigError(f"provider destination {provider.destination} does not match mode {mode}")
    stages: list[Stage] = []
    count = _counter(provider)
    window = min(cfg.max_context_tokens, provider.context_window) if provider else cfg.max_context_tokens
    if cfg.reserved_output_tokens >= window:
        raise LLMConfigError("LLM_RESERVED_OUTPUT_TOKENS must be smaller than the context window")
    input_budget = window - cfg.reserved_output_tokens

    with _timed(stages, "security_screening") as st:
        q = gateway.screen_user_text("question", question, destination)
        hist = [gateway.screen_user_text(f"history[{i}]", h.content, destination) for i, h in enumerate(history or [])]
        candidates = []
        screened: dict[str, Screened] = {}
        for r in results:
            sc = gateway.screen_source(str(r["chunk_id"]), r["content"], r.get("classification"), destination)
            screened[sc.key] = sc
            heading = " > ".join(r.get("heading_path") or []) or r.get("heading")
            kw = (r.get("scores") or {}).get("keyword") or {}
            candidates.append(Candidate(
                chunk_id=str(r["chunk_id"]), document_id=str(r["document_id"]), title=r.get("document_title") or "Untitled",
                page=r.get("source_page"), section=heading, classification=sc.classification, text=sc.text,
                final_rank=r.get("final_rank") or r.get("rank") or 0, semantic_similarity=r.get("vector_similarity"),
                keyword_rank=r.get("keyword_rank"), exact_matches=int(kw.get("exact_matches") or 0),
                injection=sc.injection, redactions=sc.redactions))
        st.detail = {"redactions": sum(sum(c.redactions.values()) for c in candidates) + sum(q.redactions.values()),
                     "injection_flagged_sources": sum(1 for c in candidates if c.injection)}

    history_msgs = [ChatMessage(h.role, s.text) for h, s in zip(history or [], hist, strict=True)]
    with _timed(stages, "context_selection") as st:
        skeleton = build_messages(q.text, [], history_msgs)
        fixed = count(skeleton).tokens
        overhead = REQUEST_OVERHEAD_TOKENS + MESSAGE_OVERHEAD_TOKENS

        def count_block(block: str) -> int:
            return max(1, count([ChatMessage("user", block)]).tokens - overhead)

        selection = build_context(candidates, final_top_k=cfg.final_top_k, available_tokens=max(0, input_budget - fixed),
                                  count_block=count_block, min_similarity=cfg.min_evidence_similarity,
                                  injection_action=cfg.injection_action)
        st.detail = {"selected": len(selection.selected), "excluded": len(selection.excluded), **selection.evidence}

    with _timed(stages, "prompt_construction"):
        messages = build_messages(q.text, [s.block for s in selection.selected], history_msgs)

    with _timed(stages, "policy_evaluation") as st:
        # Only what is actually included is classified: the question, the history and the selected sources
        # (with their pre-redaction findings). Excluded chunks never leave, so they do not affect the decision.
        parts = [q, *hist] + [replace(screened[s.candidate.chunk_id], key=s.source_id) for s in selection.selected]
        decision = gateway.decide(destination, parts, principal.permissions, principal.clearance)
        st.status = "ok" if decision.allowed else "denied"
        st.detail = {"decision": decision.decision, "classification": decision.classification}

    with _timed(stages, "token_budget_validation") as st:
        tc: TokenCount = count(messages)
        token_check = {"input_tokens": tc.tokens, "method": tc.method, "exact": tc.exact, "input_budget": input_budget,
                       "context_window": window, "reserved_output_tokens": cfg.reserved_output_tokens,
                       "within_budget": tc.tokens <= input_budget}
        st.status = "ok" if token_check["within_budget"] else "error"
        st.detail = {k: token_check[k] for k in ("input_tokens", "input_budget", "method")}

    return PreparedRequest(request_id or str(uuid.uuid4()), mode, destination, q, hist, selection, messages, decision,
                           token_check, provider.info() if provider else None, stages)


@dataclass
class Outcome:
    status: str                        # answered | insufficient_evidence | denied | llm_error | retrieval_only | over_budget
    answer: str | None
    citations: list[dict[str, Any]]
    citation_check: dict[str, Any]
    usage: dict[str, Any]
    error: dict[str, Any] | None = None
    result: GenerationResult | None = None


def validate_citations(text: str, prepared: PreparedRequest) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Map [Sx] markers to the selected sources. IDs the model invented are reported, never resolved."""
    by_id = {s.source_id: s for s in prepared.selection.selected}
    cited = list(dict.fromkeys(_CITE.findall(text or "")))
    valid = [c for c in cited if c in by_id]
    invalid = [c for c in cited if c not in by_id]
    citations = [{"source_id": c, "document_id": by_id[c].candidate.document_id, "chunk_id": by_id[c].candidate.chunk_id,
                  "page": by_id[c].candidate.page, "title": by_id[c].candidate.title} for c in valid]
    check = {"cited": cited, "valid": valid, "invalid": invalid, "all_valid": not invalid, "has_citations": bool(valid)}
    return citations, check


def generate(prepared: PreparedRequest, provider: LLMProvider, cancel: threading.Event | None = None) -> Outcome:
    """Send the approved payload. Refuses anything `prepare` did not approve. No fallback on failure."""
    empty = {"cited": [], "valid": [], "invalid": [], "all_valid": True, "has_citations": False}
    if prepared.destination == "none":
        return Outcome("retrieval_only", None, [], empty, {})
    if provider.destination != prepared.destination:
        raise LLMConfigError("provider destination changed after approval")
    if not prepared.decision.allowed:
        return Outcome("denied", None, [], empty, {})
    if not prepared.token_check["within_budget"]:
        return Outcome("over_budget", None, [], empty, {})
    if not prepared.selection.evidence["sufficient"]:
        return Outcome("insufficient_evidence", None, [], empty, {})
    with _timed(prepared.stages, "llm_request") as st:
        req = GenerationRequest(prepared.messages, prepared.token_check["reserved_output_tokens"], request_id=prepared.request_id)
        try:
            result = provider.generate(req, cancel)
        except LLMError as exc:
            st.status = "error"
            st.detail = {"code": exc.code}
            return Outcome("llm_error", None, [], empty, {}, error={"code": exc.code, "message": str(exc)})
        st.detail = {"model": result.model, "attempts": result.attempts}
    with _timed(prepared.stages, "citation_validation") as st:
        citations, check = validate_citations(result.text, prepared)
        st.status = "ok" if check["all_valid"] else "error"
        st.detail = {k: check[k] for k in ("valid", "invalid")}
    usage = {"input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
             "input_tokens_preflight": prepared.token_check["input_tokens"], "preflight_method": prepared.token_check["method"]}
    return Outcome("answered", result.text, citations, check, usage, result=result)


__all__ = ["SYSTEM_INSTRUCTIONS", "LLMConfigError", "Outcome", "PipelineConfig", "PreparedRequest", "PrincipalView",
           "generate", "prepare", "validate_citations"]
