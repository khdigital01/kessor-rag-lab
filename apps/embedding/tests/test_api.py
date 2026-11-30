"""Embedding API validation with a stub model (unit tests; no weights needed).
The real model is exercised by tests/integration/test_services.py."""
from __future__ import annotations

import asyncio

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import main


class StubModel:
    ready = True
    load_error = None

    class info:  # noqa: N801
        name, dimension, pooling, weights_sha256 = "BAAI/bge-m3", 1024, "cls", "x"

    def count_tokens(self, texts):
        return [len(t.split()) + 2 for t in texts]

    def encode(self, texts, normalize=True):
        v = np.ones((len(texts), 1024), dtype=np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True) if normalize else v


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "model", StubModel())
    main._semaphore = asyncio.Semaphore(1)
    return TestClient(main.app)


def test_health_and_models(client):
    assert client.get("/health").json()["status"] == "ok"
    m = client.get("/v1/models").json()["data"][0]
    assert m["dimension"] == 1024 and m["device"] == "cpu" and m["normalization"] == "l2"


def test_single_and_batch(client):
    r = client.post("/v1/embeddings", json={"input": "hello world"})
    assert r.status_code == 200
    body = r.json()
    assert body["dimension"] == 1024 and len(body["data"]) == 1
    assert abs(np.linalg.norm(body["data"][0]["embedding"]) - 1.0) < 1e-5
    r = client.post("/v1/embeddings", json={"input": ["a", "b", "c"]})
    assert [d["index"] for d in r.json()["data"]] == [0, 1, 2]


def test_rejects_empty_and_unknown_model(client):
    assert client.post("/v1/embeddings", json={"input": []}).status_code == 422
    assert client.post("/v1/embeddings", json={"input": ["  "]}).status_code == 422
    r = client.post("/v1/embeddings", json={"input": "x", "model": "text-embedding-3-large"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "unknown_model"


def test_batch_and_token_limits(client, monkeypatch):
    too_many = ["x"] * (main.settings.max_batch_items + 1)
    assert client.post("/v1/embeddings", json={"input": too_many}).status_code == 413
    long_text = "word " * (main.settings.max_tokens + 10)
    r = client.post("/v1/embeddings", json={"input": long_text[: main.settings.max_input_chars - 1]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "token_limit_exceeded"


def test_not_ready(client, monkeypatch):
    stub = StubModel()
    stub.ready = False
    monkeypatch.setattr(main, "model", stub)
    assert client.get("/ready").status_code == 503
    assert client.post("/v1/embeddings", json={"input": "x"}).status_code == 503
