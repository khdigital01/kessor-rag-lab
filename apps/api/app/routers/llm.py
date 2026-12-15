"""Phase 2 APIs: chat (retrieval-only, local LLM, external LLM), prompt preview, provider overview,
request traces and the LLM security summary.

Every request runs the same lifecycle:
  authentication -> tenant and permission resolution -> query validation -> retrieval
  (semantic / keyword / hybrid, filtered by row-level security) -> security screening ->
  context selection -> prompt construction -> policy evaluation -> token-budget validation ->
  approved LLM request -> citation validation -> response + trace.
Retrieval-only mode stops after context selection. Pipeline outcomes (answered, denied,
insufficient evidence, model error) return HTTP 200 with an explicit `status`; HTTP errors are
used for disabled or unconfigured features and invalid requests.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from llm.gateway import POLICY_MATRIX, SecurityGateway
from llm.pipeline import LLMConfigError, Outcome, PipelineConfig, PreparedRequest, PrincipalView, generate, prepare, validate_citations
from llm.registry import ProviderNotConfigured, build_provider, effective_window, gateway_config, overview
from llm.types import ChatMessage, GenerationRequest, LLMError, Stage
from shared.audit import record_audit
from shared.config import get_settings
from shared.db import new_session
from shared.embeddings_client import get_embedding_client
from shared.models import RagRequest, utcnow

from ..auth.principal import Principal
from ..deps import RequestCtx, rate_limit, require, require_any
from ..errors import ApiError, not_found
from .search import SearchRequest, run_search

router = APIRouter(tags=["llm"])
Mode = Literal["retrieval_only", "local_llm", "external_llm"]
SearchMode = Literal["semantic", "keyword", "hybrid"]


class HistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    mode: Mode | None = Field(None, description="Defaults to LLM_MODE when LLM_ENABLED=true, otherwise retrieval_only")
    search_mode: SearchMode = "hybrid"
    kb_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    document_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    classifications: list[Literal["public", "internal", "confidential", "restricted"]] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list, max_length=5)
    history: list[HistoryTurn] = Field(default_factory=list, max_length=10)
    retrieval_top_k: int | None = Field(None, ge=1, le=50, description="Results retrieved before context selection")


class PreviewRequest(ChatRequest):
    mode: Literal["local_llm", "external_llm"] = "local_llm"


def _settings_mode(body: ChatRequest) -> str:
    s = get_settings()
    return body.mode or (s.llm_mode if s.llm_enabled else "retrieval_only")


def _pipeline_cfg() -> PipelineConfig:
    s = get_settings()
    return PipelineConfig(final_top_k=s.llm_final_top_k, max_context_tokens=s.llm_max_context_tokens,
                          reserved_output_tokens=s.llm_reserved_output_tokens,
                          min_evidence_similarity=s.llm_min_evidence_similarity, injection_action=s.llm_injection_action)


def _retrieve(ctx: RequestCtx, body: ChatRequest) -> tuple[dict[str, Any], list[Stage]]:
    s = get_settings()
    req = SearchRequest(query=body.question, kb_ids=body.kb_ids, document_ids=body.document_ids,
                        classifications=list(body.classifications), languages=body.languages,
                        top_k=body.retrieval_top_k or s.search_final_k, record=False)
    t0 = time.perf_counter()
    out = run_search(ctx, req, body.search_mode, record=False)
    t = out["timings"]
    stages = [
        Stage("authentication_and_tenant", detail={"org": ctx.principal.org_slug, "auth": ctx.principal.account_type}),
        Stage("query_validation", detail={"chars": len(body.question), "language": out["query_language"]}),
    ]
    if "query_embedding_ms" in t:
        stages.append(Stage("query_tokenization_and_embedding", ms=t["query_embedding_ms"], detail={"local": True}))
    if "vector_ms" in t:
        stages.append(Stage("semantic_retrieval", ms=t["vector_ms"], detail={"candidates": out["retrievers"]["semantic"]["candidates"]}))
    if "keyword_ms" in t:
        stages.append(Stage("keyword_retrieval", ms=t["keyword_ms"], detail={"candidates": out["retrievers"]["keyword"]["candidates"]}))
    if "fusion_ms" in t:
        stages.append(Stage("rrf_hybrid_ranking", ms=t["fusion_ms"], detail={"rrf_k": out["params"]["rrf_k"]}))
    stages.append(Stage("reranking", status="skipped", detail={"reason": "no reranker configured"}))
    out["_retrieval_ms"] = (time.perf_counter() - t0) * 1000
    return out, stages


def _prepare(ctx: RequestCtx, body: ChatRequest, mode: str, *, for_chat: bool) -> tuple[PreparedRequest, Any, dict, list[Stage], str | None]:
    s = get_settings()
    provider, provider_note = None, None
    if mode != "retrieval_only":
        if for_chat and not s.llm_enabled:
            raise ApiError(409, "llm_disabled", "Answer generation is disabled (LLM_ENABLED=false). Use retrieval_only or "
                                                "the prompt preview.")
        try:
            provider = build_provider(mode, s)
        except ProviderNotConfigured as exc:
            if for_chat:
                raise ApiError(503, "llm_not_configured", exc.reason) from exc
            provider_note = exc.reason
    out, stages = _retrieve(ctx, body)
    principal = PrincipalView(str(ctx.user_id), frozenset(ctx.principal.permissions), ctx.principal.clearance_level)
    history = [ChatMessage(h.role, h.content) for h in body.history]
    try:
        prepared = prepare(question=body.question, results=out["results"], mode=mode, provider=provider,
                           gateway=SecurityGateway(gateway_config(s)), cfg=_pipeline_cfg(), principal=principal,
                           history=history)
    except LLMConfigError as exc:
        raise ApiError(503, "llm_misconfigured", str(exc)) from exc
    prepared.stages[:0] = stages
    return prepared, provider, out, stages, provider_note


def _record(db: Session, principal: Principal, request_meta: dict[str, Any], p: PreparedRequest, *, kind: str,
            search_mode: str, question: str, status: str, outcome: Outcome | None, latency_ms: float,
            transmitted: bool, error_code: str | None = None) -> None:
    """Insert the trace row and audit event. Insert-only: the API role cannot update or delete traces."""
    s = get_settings()
    d = p.decision
    if outcome is not None and outcome.error:
        error_code = outcome.error.get("code")
    db.add(RagRequest(
        id=uuid.UUID(p.request_id), org_id=principal.org_id, user_id=principal.user_id, kind=kind, mode=p.mode,
        search_mode=search_mode, destination=p.destination, provider=(p.provider or {}).get("provider"),
        model=(p.provider or {}).get("model"), status=status, policy_decision=d.decision, classification=d.classification,
        external_transmission=transmitted, question_sha256=hashlib.sha256(question.encode("utf-8")).hexdigest(),
        question_chars=len(question), question_text=question if s.llm_diagnostic_logging else None,
        selected_chunk_ids=[uuid.UUID(x.candidate.chunk_id) for x in p.selection.selected],
        excluded=p.selection.excluded,
        gateway={"reasons": d.reasons, "inputs": d.inputs, "redactions": d.redactions, "injection_flags": d.injection_flags,
                 "evidence": p.selection.evidence, "token_check": p.token_check, "policy_version": d.policy_version},
        stages=[st.as_dict() for st in p.stages], usage=(outcome.usage if outcome else {}),
        latency_ms=round(latency_ms, 1), error_code=error_code,
    ))
    db.flush()  # the trace row must exist before the audit row that references it
    record_audit(db, f"llm.{kind}", org_id=principal.org_id, actor_user_id=principal.user_id, resource_type="rag_request",
                 resource_id=p.request_id, outcome="denied" if d.decision == "deny" else "success", **request_meta,
                 details={"mode": p.mode, "decision": d.decision, "status": status, "external_transmission": transmitted})


def _meta(ctx: RequestCtx) -> dict[str, Any]:
    from ..deps import _client_ip

    return {"ip": _client_ip(ctx.request), "user_agent": ctx.request.headers.get("user-agent"),
            "request_id": getattr(ctx.request.state, "request_id", None)}


def _security(p: PreparedRequest, transmitted: bool) -> dict[str, Any]:
    d = p.decision
    return {"destination": p.destination, "external_transmission": transmitted, "policy_decision": d.decision,
            "classification": d.classification, "reasons": d.reasons, "redactions": d.redactions,
            "injection_flags": d.injection_flags, "policy_version": d.policy_version}


@router.get("/api/v1/llm/providers", summary="Configured answer-generation modes and providers (no credentials)")
def providers(ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    return overview(get_settings())


@router.post("/api/v1/llm/preview", summary="Prompt Preview: the exact approved payload, never transmitted")
def preview(body: PreviewRequest, ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    s = get_settings()
    rate_limit(ctx.principal, "chat", s.rate_limit_chat_per_min)
    t0 = time.perf_counter()
    p, provider, out, _stages, note = _prepare(ctx, body, body.mode, for_chat=False)
    window, warnings = effective_window(s, provider)
    would_send = bool(s.llm_enabled and provider is not None and p.can_send)
    _record(ctx.db, ctx.principal, _meta(ctx), p, kind="preview", search_mode=body.search_mode, question=body.question, status="previewed", outcome=None,
            latency_ms=(time.perf_counter() - t0) * 1000, transmitted=False)
    ctx.db.commit()
    return {
        "request_id": p.request_id, "mode": p.mode, "destination": p.destination, "transmitted": False,
        "would_send": would_send,
        "why_not": None if would_send else ("LLM_ENABLED=false" if not s.llm_enabled else note or
                                            ("policy denied" if not p.decision.allowed else
                                             p.selection.evidence["reason"] if not p.selection.evidence["sufficient"] else
                                             "over the token budget")),
        "provider": p.provider, "provider_note": note, "llm_enabled": s.llm_enabled,
        "payload": p.outbound_payload((p.provider or {}).get("model")),
        "payload_note": "This is the redacted payload after policy screening. Credentials and headers are never shown.",
        "tokens": {**p.token_check, "effective_context_tokens": window, "warnings": warnings},
        "sources": p.sources(), "excluded": p.selection.excluded, "evidence": p.selection.evidence,
        "security": {**_security(p, False), "inputs": p.decision.inputs},
        "stages": [st.as_dict() for st in p.stages], "trace_url": f"/api/v1/requests/{p.request_id}/trace",
    }


@router.post("/api/v1/chat", summary="Ask a question: retrieval-only evidence or an approved, cited LLM answer")
def chat(body: ChatRequest, ctx: RequestCtx = Depends(require("search.execute"))) -> dict:
    s = get_settings()
    rate_limit(ctx.principal, "chat", s.rate_limit_chat_per_min)
    t0 = time.perf_counter()
    mode = _settings_mode(body)
    p, provider, out, _stages, _note = _prepare(ctx, body, mode, for_chat=True)
    if provider is None:  # retrieval_only: stop after context selection
        outcome = Outcome("retrieval_only", None, [], {"cited": [], "valid": [], "invalid": [], "all_valid": True,
                                                       "has_citations": False}, {})
    else:
        outcome = generate(p, provider)
    transmitted = p.destination == "external" and outcome.status in ("answered", "llm_error")
    _record(ctx.db, ctx.principal, _meta(ctx), p, kind="chat", search_mode=body.search_mode, question=body.question,
            status=outcome.status,
            outcome=outcome, latency_ms=(time.perf_counter() - t0) * 1000, transmitted=transmitted)
    ctx.db.commit()
    return {
        "request_id": p.request_id, "mode": mode, "status": outcome.status, "answer": outcome.answer,
        "citations": outcome.citations, "citation_check": outcome.citation_check, "usage": outcome.usage,
        "security": _security(p, transmitted), "error": outcome.error,
        "fallback": None if outcome.status != "llm_error" else "none: retrieved evidence is returned instead",
        "evidence": {**p.selection.evidence, "sources": p.sources(), "excluded": p.selection.excluded},
        "retrieval": {"search_mode": body.search_mode, "result_count": len(out["results"]), "timings": out["timings"]},
        "provider": p.provider, "stages": [st.as_dict() for st in p.stages],
        "trace_url": f"/api/v1/requests/{p.request_id}/trace",
    }


@router.post("/api/v1/chat/stream", summary="Streaming chat (server-sent events); policy is checked before any token is requested")
def chat_stream(body: ChatRequest, ctx: RequestCtx = Depends(require("search.execute"))) -> StreamingResponse:
    s = get_settings()
    rate_limit(ctx.principal, "chat", s.rate_limit_chat_per_min)
    t0 = time.perf_counter()
    mode = _settings_mode(body)
    if mode == "retrieval_only":
        raise ApiError(400, "stream_requires_llm", "Streaming is only available for local_llm or external_llm; "
                                                   "use POST /api/v1/chat for retrieval_only")
    p, provider, _out, _stages, _note = _prepare(ctx, body, mode, for_chat=True)
    blocked = None if p.can_send else ("denied" if not p.decision.allowed else
                                       "insufficient_evidence" if not p.selection.evidence["sufficient"] else "over_budget")
    principal, meta = ctx.principal, _meta(ctx)
    if blocked:  # nothing will be sent: record now
        _record(ctx.db, principal, meta, p, kind="chat", search_mode=body.search_mode, question=body.question,
                status=blocked, outcome=None, latency_ms=(time.perf_counter() - t0) * 1000, transmitted=False)
        ctx.db.commit()
    external = p.destination == "external"
    cancel = threading.Event()

    def sse(event: str, data: Any) -> str:
        return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"

    def events():  # noqa: ANN202
        yield sse("meta", {"request_id": p.request_id, "mode": mode,
                           "security": _security(p, bool(not blocked and external)),
                           "sources": [{k: v for k, v in x.items() if k != "text"} for x in p.sources()]})
        if blocked:
            yield sse("done", {"status": blocked, "evidence": p.selection.evidence})
            return
        parts: list[str] = []
        status, error = "answered", None
        try:
            req = GenerationRequest(p.messages, p.token_check["reserved_output_tokens"], request_id=p.request_id)
            for piece in provider.stream(req, cancel):
                parts.append(piece)
                yield sse("token", {"text": piece})
        except LLMError as exc:
            status, error = "llm_error", {"code": exc.code, "message": str(exc)}
        except GeneratorExit:  # client disconnected
            cancel.set()
            status = "cancelled"
            raise
        finally:
            citations, check = validate_citations("".join(parts), p)
            p.stages.append(Stage("llm_stream", status="ok" if status == "answered" else "error",
                                  detail={"chunks": len(parts), "status": status}))
            outcome = Outcome(status, None, citations, check, {}, error=error)
            with new_session(principal.tenant()) as sess:
                _record(sess, principal, meta, p, kind="chat", search_mode=body.search_mode, question=body.question,
                        status=status, outcome=outcome, latency_ms=(time.perf_counter() - t0) * 1000,
                        transmitted=external)
                sess.commit()
        yield sse("done", {"status": status, "error": error, "citations": citations, "citation_check": check})

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


@router.get("/api/v1/requests/{request_id}/trace", summary="Stages, timings and decisions of a chat or preview request")
def trace(request_id: uuid.UUID, ctx: RequestCtx = Depends(require_any("search.execute", "audit.read"))) -> dict:
    """Owners see their own traces; auditors see any trace in their organization. Others get 404."""
    r = ctx.db.get(RagRequest, request_id)  # row-level security limits this to the caller's organization
    if r is None or (r.user_id != ctx.user_id and not ctx.principal.has("audit.read")):
        raise not_found("Request")
    visible = set()
    if r.selected_chunk_ids:
        visible = {row[0] for row in ctx.db.execute(text("SELECT id FROM document_chunks WHERE id = ANY(:ids)"),
                                                    {"ids": list(r.selected_chunk_ids)})}
    return {"request_id": r.id, "kind": r.kind, "mode": r.mode, "search_mode": r.search_mode, "destination": r.destination,
            "provider": r.provider, "model": r.model, "status": r.status, "policy_decision": r.policy_decision,
            "classification": r.classification, "external_transmission": r.external_transmission,
            "question": {"sha256": r.question_sha256, "chars": r.question_chars, "text": r.question_text},
            "selected_chunk_ids": [c for c in r.selected_chunk_ids if c in visible],
            "hidden_chunk_count": len([c for c in r.selected_chunk_ids if c not in visible]),
            "excluded": [e for e in (r.excluded or []) if uuid.UUID(e["chunk_id"]) in visible] if r.excluded else [],
            "gateway": r.gateway, "stages": r.stages, "usage": r.usage, "latency_ms": r.latency_ms,
            "error_code": r.error_code, "created_at": r.created_at.isoformat()}


def _model_inventory() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    manifest_path = Path("/app/scripts/models/bge-m3.manifest.json")
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    try:
        live = get_embedding_client().models()
    except Exception:  # noqa: BLE001
        live = {}
    items.append({"name": manifest.get("repo_id", "BAAI/bge-m3"), "type": "embedding (dense, 1024)", "role": "retrieval",
                  "revision": manifest.get("revision") or live.get("revision"), "license": manifest.get("license"),
                  "source": "Hugging Face Hub (downloaded once by rag-model-init)", "weights_sha256": live.get("weights_sha256"),
                  "tokenizer": "tokenizer.json of the same revision", "runtime": "sentence-transformers on CPU, offline",
                  "status": "loaded" if live.get("loaded") else "unknown"})
    ov = overview(get_settings())
    for m in ov["modes"]:
        if m.get("provider"):
            items.append({"name": m["provider"]["model"], "type": "generative LLM" if not m.get("test_double") else "test double",
                          "role": m["mode"], "destination": m["destination"], "endpoint": m["provider"].get("endpoint"),
                          "status": "enabled" if m.get("available") else m.get("reason", "disabled")})
    return items


@router.get("/api/v1/llm/security-summary", summary="LLM policy, provider inventory and request decisions (last 30 days)")
def security_summary(ctx: RequestCtx = Depends(require_any("audit.read", "system.configure"))) -> dict:
    since = utcnow() - timedelta(days=30)
    rows = ctx.db.scalars(select(RagRequest).where(RagRequest.created_at >= since).order_by(RagRequest.created_at.desc())
                          .limit(5000)).all()
    by = Counter((r.kind, r.mode, r.status, r.policy_decision) for r in rows)
    redactions: Counter[str] = Counter()
    injections = 0
    for r in rows:
        for red in (r.gateway or {}).get("redactions", []):
            redactions[red["kind"]] += int(red.get("count", 0))
        injections += len((r.gateway or {}).get("injection_flags", []))
    recent_denied = [{"request_id": r.id, "mode": r.mode, "classification": r.classification,
                      "reasons": (r.gateway or {}).get("reasons", []), "created_at": r.created_at.isoformat()}
                     for r in rows if r.policy_decision == "deny"][:20]
    return {
        "policy_matrix": POLICY_MATRIX, "configuration": {k: v for k, v in overview(get_settings()).items() if k != "policy_matrix"},
        "requests": [{"kind": k[0], "mode": k[1], "status": k[2], "decision": k[3], "count": n} for k, n in by.most_common()],
        # Requests answered by the test MockProvider never leave the process; report them separately.
        "external_transmissions": sum(1 for r in rows if r.external_transmission and r.provider != "mock"),
        "mock_provider_requests": sum(1 for r in rows if r.provider == "mock"),
        "blocked_requests": sum(1 for r in rows if r.policy_decision == "deny"),
        "redaction_events": dict(redactions), "injection_flags": injections, "recent_denied": recent_denied,
        "model_inventory": _model_inventory(),
        "note": "Counts only. Prompts, answers and source text are not stored.",
    }
