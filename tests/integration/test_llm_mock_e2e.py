"""End-to-end answer generation with MOCK providers (Tests H, I, L).

Runs the real FastAPI application in-process inside the rag-api container: real authentication, real
row-level security, real local embeddings and retrieval, the real security gateway. Only the language
model is replaced by an in-memory mock that records the exact outbound payload, and the LLM settings
are overridden for this test process only. The running stack keeps LLM_ENABLED=false; nothing is
sent to any real model.
"""
from __future__ import annotations

import json
import re

import pytest
from support.live import token

from llm.providers import MockProvider

pytestmark = pytest.mark.integration

ALLOWED_PAYLOAD_KEYS = {"model", "messages", "max_tokens", "temperature", "stream"}
BASE_ENV = {"LLM_ENABLED": "true", "LLM_MODE": "local_llm", "LOCAL_LLM_PROVIDER": "mock", "RATE_LIMIT_CHAT_PER_MIN": "1000"}


@pytest.fixture()
def harness(monkeypatch: pytest.MonkeyPatch):
    from shared.config import get_settings

    if get_settings().is_production:
        pytest.skip("mock providers are refused in production")

    def configure(**env: str) -> dict[str, MockProvider]:
        for k, v in {**BASE_ENV, **env}.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()
        mocks = {"local_llm": MockProvider(destination="local"),
                 "external_llm": MockProvider(destination="external", model="mock-external")}
        import app.routers.llm as llm_router
        from llm.registry import ProviderNotConfigured

        def fake_build(mode: str, s):  # noqa: ANN001, ANN202
            if mode == "external_llm" and not s.allow_external_llm:
                raise ProviderNotConfigured(mode, "External language models are disabled (ALLOW_EXTERNAL_LLM=false)")
            return mocks[mode]

        monkeypatch.setattr(llm_router, "build_provider", fake_build)
        return mocks

    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app, client=("127.0.0.1", 50000))  # audit_events.ip is an inet column
    yield client, configure
    client.close()
    get_settings.cache_clear()


def _auth(user: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token(user)}"}


def _payload_is_minimal(payload: dict) -> None:
    assert set(payload) == ALLOWED_PAYLOAD_KEYS
    assert [m["role"] for m in payload["messages"]][0] == "system" and payload["messages"][-1]["role"] == "user"
    text = json.dumps(payload)
    for forbidden in ("embedding", "token_ids", "chunk_id", "vector_similarity"):
        assert forbidden not in text
    assert not re.search(r"\[\s*-?\d+\.\d+\s*,\s*-?\d+\.\d+\s*,\s*-?\d+\.\d+", text)


def test_local_mock_answer_with_validated_citations(harness):
    client, configure = harness
    mocks = configure()
    r = client.post("/api/v1/chat", json={"question": "MySQL refuses", "mode": "local_llm"}, headers=_auth("manager.dev"))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "answered" and d["answer"]
    assert d["security"]["destination"] == "local" and d["security"]["external_transmission"] is False
    assert d["citations"] and d["citation_check"]["all_valid"] and d["citations"][0]["source_id"] == "S1"
    assert len(mocks["local_llm"].received) == 1 and mocks["external_llm"].received == []
    sent = mocks["local_llm"].received[0]
    _payload_is_minimal(sent)
    user = sent["messages"][-1]["content"]
    assert re.findall(r'<source id="(S\d+)"', user) == [s["source_id"] for s in d["evidence"]["sources"]]
    if any("MySQL Troubleshooting Runbook" in s["title"] for s in d["evidence"]["sources"]):
        assert "MySQL" in d["evidence"]["sources"][0]["title"]
    stages = [s["stage"] for s in d["stages"]]
    assert stages.index("policy_evaluation") < stages.index("llm_request") < stages.index("citation_validation")
    trace = client.get(d["trace_url"], headers=_auth("manager.dev")).json()
    assert trace["status"] == "answered" and trace["provider"] == "mock" and trace["question"]["text"] is None


def test_invented_citations_are_reported_not_resolved(harness):
    client, configure = harness
    mocks = configure()
    mocks["local_llm"].answer = "Check that mysqld is running [S1]. Also see [S9]."
    d = client.post("/api/v1/chat", json={"question": "MySQL refuses", "mode": "local_llm"}, headers=_auth("manager.dev")).json()
    assert d["citation_check"]["invalid"] == ["S9"] and d["citation_check"]["all_valid"] is False
    assert [c["source_id"] for c in d["citations"]] == ["S1"]


def test_local_failure_never_falls_back_to_external(harness):
    client, configure = harness
    mocks = configure(ALLOW_EXTERNAL_LLM="true", EXTERNAL_LLM_PROVIDER="mock")
    mocks["local_llm"].fail_with = "unavailable"
    d = client.post("/api/v1/chat", json={"question": "MySQL refuses", "mode": "local_llm"}, headers=_auth("admin.dev")).json()
    assert d["status"] == "llm_error" and d["error"]["code"] == "unavailable"
    assert d["fallback"].startswith("none") and d["evidence"]["sources"]
    assert mocks["external_llm"].received == [] and d["security"]["external_transmission"] is False


def test_external_mock_receives_only_public_content(harness):
    client, configure = harness
    mocks = configure(ALLOW_EXTERNAL_LLM="true", EXTERNAL_LLM_PROVIDER="mock", LLM_QUESTION_DEFAULT_CLASSIFICATION="public")
    # Internal documents are never sent to an external model.
    d = client.post("/api/v1/chat", json={"question": "MySQL refuses", "mode": "external_llm"}, headers=_auth("admin.dev")).json()
    assert d["status"] == "denied" and mocks["external_llm"].received == []
    assert any("internal content must not leave" in x for x in d["security"]["reasons"])
    # A role without llm.external is refused even for public content.
    d = client.post("/api/v1/chat", json={"question": "Which VPS plan has 4 vCPU?", "mode": "external_llm",
                                          "classifications": ["public"]}, headers=_auth("manager.dev")).json()
    assert d["status"] == "denied" and any("llm.external" in x for x in d["security"]["reasons"])
    assert mocks["external_llm"].received == []
    # Public-only evidence, authorized role: the approved, redacted payload is the only thing sent.
    d = client.post("/api/v1/chat", json={"question": "Which VPS plan has 4 vCPU and how much RAM?", "mode": "external_llm",
                                          "classifications": ["public"]}, headers=_auth("admin.dev")).json()
    assert {s["classification"] for s in d["evidence"]["sources"]} <= {"public"}
    print(f"external public-only request: status={d['status']} evidence={d['evidence']['reason']}")
    if d["status"] == "answered":
        assert d["security"]["external_transmission"] is True and len(mocks["external_llm"].received) == 1
        sent = mocks["external_llm"].received[0]
        _payload_is_minimal(sent)
        for s in d["evidence"]["sources"]:
            assert s["text"] in sent["messages"][-1]["content"]
    else:  # weak evidence: refused before transmission
        assert d["status"] == "insufficient_evidence" and mocks["external_llm"].received == []
    assert mocks["local_llm"].received == []


def test_prompt_preview_with_llm_enabled_still_transmits_nothing(harness):
    client, configure = harness
    mocks = configure()
    d = client.post("/api/v1/llm/preview", json={"question": "MySQL refuses", "mode": "local_llm"},
                    headers=_auth("manager.dev")).json()
    assert d["transmitted"] is False and d["would_send"] is True
    assert mocks["local_llm"].received == [] and mocks["external_llm"].received == []
    _payload_is_minimal(d["payload"])


def test_streaming_checks_policy_first_and_validates_citations(harness):
    client, configure = harness
    mocks = configure()
    with client.stream("POST", "/api/v1/chat/stream", json={"question": "MySQL refuses", "mode": "local_llm"},
                       headers=_auth("manager.dev")) as r:
        assert r.status_code == 200
        body = "".join(r.iter_text())
    events = [(m.group(1), json.loads(m.group(2))) for m in re.finditer(r"event: (\w+)\ndata: (.*)\n\n", body)]
    kinds = [e for e, _ in events]
    assert kinds[0] == "meta" and kinds[-1] == "done" and "token" in kinds
    assert events[0][1]["security"]["policy_decision"] == "allow"
    done = events[-1][1]
    assert done["status"] == "answered" and done["citation_check"]["all_valid"]
    assert len(mocks["local_llm"].received) == 1
