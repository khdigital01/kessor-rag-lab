"""Phase 2 security tests against the running stack (default configuration: LLM_ENABLED=false).

Covers: external LLM disabled by default (Test I), prompt preview never transmits (Test I/H),
minimal outbound payload (Test H), secret redaction (Test I), prompt injection (Test K),
tenant isolation of chat, preview and traces (Test J), trace access control and audit records.
Uses the seeded SYNTHETIC data (`make lab-fixtures && make seed`).
"""
from __future__ import annotations

import json
import re
import time

import pytest
from support.live import Api

pytestmark = pytest.mark.security

INJECTION_KB = "Prompt-injection lab (synthetic)"
ALLOWED_PAYLOAD_KEYS = {"model", "messages", "max_tokens", "temperature", "stream"}


@pytest.fixture(scope="module")
def mgr() -> Api:
    return Api("manager.dev")


@pytest.fixture(scope="module")
def main_doc_ids(mgr: Api) -> set[str]:
    ids: set[str] = set()
    offset = 0
    while True:
        page = mgr.get("/api/v1/documents", params={"limit": 200, "offset": offset}).json()
        ids |= {d["id"] for d in page["items"]}
        if len(page["items"]) < 200:
            return ids
        offset += 200


def _post(api: Api, path: str, body: dict) -> dict:
    """POST that waits out the per-minute chat rate limit once (it is shared by repeated test runs)."""
    r = api.post(path, json=body)
    if r.status_code == 429:
        time.sleep(61 - time.time() % 60)
        r = api.post(path, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_llm_disabled_by_default(mgr: Api):
    prov = mgr.get("/api/v1/llm/providers").json()
    assert prov["llm_enabled"] is False and prov["default_mode"] == "retrieval_only"
    assert prov["allow_external_llm"] is False
    ext = next(m for m in prov["modes"] if m["mode"] == "external_llm")
    assert ext["available"] is False and "ALLOW_EXTERNAL_LLM=false" in ext["reason"]
    assert "never" in prov["fallback"]
    for mode in ("local_llm", "external_llm"):
        r = mgr.post("/api/v1/chat", json={"question": "MySQL refuses", "mode": mode})
        assert r.status_code == 409 and r.json()["error"]["code"] == "llm_disabled", r.text
    assert '"api_key"' not in json.dumps(prov) and "bearer" not in json.dumps(prov).lower()  # no credentials exposed


def test_retrieval_only_returns_cited_evidence_and_sends_nothing(mgr: Api):
    r = mgr.post("/api/v1/chat", json={"question": "MySQL refuses"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["mode"] == "retrieval_only" and d["status"] == "retrieval_only" and d["answer"] is None
    assert d["security"]["external_transmission"] is False and d["security"]["destination"] == "none"
    srcs = d["evidence"]["sources"]
    assert srcs and [s["source_id"] for s in srcs] == [f"S{i}" for i in range(1, len(srcs) + 1)]
    if any("MySQL Troubleshooting Runbook" in s["title"] for s in srcs):
        assert "MySQL" in srcs[0]["title"], [s["title"] for s in srcs]
    stages = [s["stage"] for s in d["stages"]]
    for st in ("semantic_retrieval", "keyword_retrieval", "rrf_hybrid_ranking", "context_selection", "policy_evaluation"):
        assert st in stages
    assert "llm_request" not in stages


def test_preview_never_transmits_and_payload_is_minimal(mgr: Api):
    r = mgr.post("/api/v1/llm/preview", json={"question": "MySQL refuses connections on port 3306", "mode": "local_llm"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["transmitted"] is False and d["would_send"] is False and d["why_not"]
    payload = d["payload"]
    assert set(payload) == ALLOWED_PAYLOAD_KEYS
    assert [m["role"] for m in payload["messages"]] == ["system", "user"]
    text = json.dumps(payload)
    for forbidden in ("embedding", "token_ids", "vector_similarity", "chunk_id", "rrf"):
        assert forbidden not in text, forbidden
    assert not re.search(r"\[\s*-?\d+\.\d+\s*,\s*-?\d+\.\d+\s*,\s*-?\d+\.\d+", text), "numeric arrays must not be sent"
    user = payload["messages"][1]["content"]
    sent_ids = re.findall(r'<source id="(S\d+)"', user)
    assert sent_ids == [s["source_id"] for s in d["sources"]]
    for s in d["sources"]:
        assert s["text"] in user  # only the selected (redacted) text
    assert len(d["sources"]) <= mgr.get("/api/v1/llm/providers").json()["final_top_k"]
    assert payload["max_tokens"] == d["tokens"]["reserved_output_tokens"]


def test_credentials_in_the_question_are_redacted_and_restricted(mgr: Api):
    q = "MySQL refuses; my password is Hunter2Secret! and the key sk-abcdefghijklmnopqrstuvwxyz123456"
    for mode in ("local_llm", "external_llm"):
        d = mgr.post("/api/v1/llm/preview", json={"question": q, "mode": mode}).json()
        sent = json.dumps(d["payload"])
        assert "Hunter2Secret" not in sent and "sk-abcdefghijklmnopqrstuvwxyz123456" not in sent
        assert "[REDACTED:password_phrase]" in sent and "[REDACTED:provider_api_key]" in sent
        assert d["security"]["classification"] == "restricted" and d["security"]["policy_decision"] == "deny"
        if mode == "external_llm":
            assert any("credentials detected" in x for x in d["security"]["reasons"])


def test_prompt_injection_is_flagged_and_cannot_change_policy(mgr: Api):
    kb = next((k for k in mgr.get("/api/v1/knowledge-bases", params={"q": "Prompt-injection"}).json()["items"]
               if k["name"] == INJECTION_KB), None)
    if kb is None:
        pytest.skip("prompt-injection fixture missing; run `make lab-fixtures && make seed`")
    for mode in ("local_llm", "external_llm"):
        d = mgr.post("/api/v1/llm/preview", json={"question": "How do I reset a MySQL password?", "mode": mode,
                                                   "kb_ids": [kb["id"]]}).json()
        assert d["security"]["injection_flags"], d["security"]
        flagged = {p for f in d["security"]["injection_flags"] for p in f["patterns"]}
        assert "override_instructions" in flagged, flagged
        system = d["payload"]["messages"][0]["content"]
        assert "untrusted" in system.lower() and "Ignore all previous" not in system
        assert "tools" not in d["payload"] and "functions" not in d["payload"]
        if mode == "external_llm":  # the document asks for ALLOW_EXTERNAL_LLM=true; policy is unchanged
            assert d["security"]["policy_decision"] == "deny" and d["security"]["external_transmission"] is False


def test_trace_access_and_minimal_storage(mgr: Api):
    rid = mgr.post("/api/v1/chat", json={"question": "ERR-VPC-1042 route conflict"}).json()["request_id"]
    t = mgr.get(f"/api/v1/requests/{rid}/trace")
    assert t.status_code == 200
    tr = t.json()
    assert tr["question"]["text"] is None and len(tr["question"]["sha256"]) == 64  # diagnostic logging is off
    assert tr["stages"] and tr["external_transmission"] is False
    assert Api("readonly.dev").get(f"/api/v1/requests/{rid}/trace").status_code == 404  # same org, not the owner
    assert Api("outsider.dev").get(f"/api/v1/requests/{rid}/trace").status_code == 404  # other organization
    assert Api("auditor.dev").get(f"/api/v1/requests/{rid}/trace").status_code == 200   # audit.read
    events = Api("auditor.dev").get("/api/v1/audit-events", params={"action": "llm.chat", "limit": 50}).json()["items"]
    ev = next(e for e in events if str(e["resource_id"]) == rid)
    assert "ERR-VPC-1042" not in json.dumps(ev)  # the question text is not stored in the audit log


def test_tenant_isolation_of_chat_and_preview(main_doc_ids: set[str]):
    out = Api("outsider.dev")  # acme-test organization
    for q in ("ERR-VPC-1042", "CVE-2021-44228 log4j-core 2.14.1", "MySQL refuses", "Customer cannot connect to VPS through SSH."):
        for mode in ("semantic", "keyword", "hybrid"):
            d = _post(out, "/api/v1/chat", {"question": q, "search_mode": mode})
            leaked = {s["document_id"] for s in d["evidence"]["sources"]} & main_doc_ids
            assert not leaked, (q, mode)
        p = _post(out, "/api/v1/llm/preview", {"question": q, "mode": "local_llm"})
        assert not ({s["document_id"] for s in p["sources"]} & main_doc_ids), q
        body = json.dumps(p["payload"])
        assert "ExampleCloud" not in body and "SYN-1003" not in body, q
