"""OpenAI-compatible Chat Completions adapter.

Local runtimes (Ollama `/v1`, llama.cpp server, vLLM, LM Studio) and the OpenAI API all accept
`POST {base}/chat/completions`. The same adapter therefore serves the local and the external
destination; `OpenAIProvider` only adds the API key and the external destination.

Security notes:
  * `trust_env=False`: system proxy variables never reroute prompts.
  * Provider error bodies are not echoed to users or logs (they can contain the prompt).
  * The API key is sent only in the Authorization header and never appears in `info()`.
"""
from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from typing import Any

import httpx

from ..types import MESSAGE_OVERHEAD_TOKENS, REQUEST_OVERHEAD_TOKENS, ChatMessage, GenerationRequest, GenerationResult, LLMError, TokenCount
from .base import LLMProvider, utf8_upper_bound

RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


class OpenAICompatibleProvider(LLMProvider):
    name = "openai_compatible"

    def __init__(self, *, base_url: str, model: str, destination: str = "local", context_window: int = 8192,
                 timeout_s: float = 120.0, max_retries: int = 2, api_key: str | None = None,
                 tokenize_url: str | None = None, transport: httpx.BaseTransport | None = None):
        super().__init__(model=model, destination=destination, context_window=context_window)
        if not base_url or not model:
            raise ValueError("base_url and model are required")
        self.base_url = base_url.rstrip("/")
        self.max_retries = max(0, max_retries)
        self.tokenize_url = tokenize_url or None
        self._api_key = api_key or None
        self._client = httpx.Client(base_url=self.base_url, timeout=httpx.Timeout(timeout_s, connect=5.0),
                                    transport=transport, trust_env=False, follow_redirects=False)

    # ------------------------------------------------------------------ helpers
    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self._api_key:
            h["Authorization"] = f"Bearer {self._api_key}"
        return h

    @staticmethod
    def _safe_error(r: httpx.Response) -> str:
        try:
            err = r.json().get("error")
            code = err.get("code") or err.get("type") if isinstance(err, dict) else None
        except (ValueError, AttributeError):
            code = None
        return f"provider returned HTTP {r.status_code}" + (f" ({code})" if code else "")

    # ------------------------------------------------------------------ generation
    def generate(self, req: GenerationRequest, cancel: threading.Event | None = None) -> GenerationResult:
        payload = req.payload(self.model)
        last: LLMError | None = None
        t0 = time.perf_counter()
        for attempt in range(1, self.max_retries + 2):
            if cancel is not None and cancel.is_set():
                raise LLMError("cancelled", "Request cancelled")
            try:
                r = self._client.post("/chat/completions", json=payload, headers=self._headers())
            except httpx.TimeoutException:
                last = LLMError("timeout", "The language model did not answer in time", retryable=True)
            except httpx.HTTPError as exc:
                last = LLMError("unreachable", f"The language model endpoint is unreachable ({type(exc).__name__})", retryable=True)
            else:
                if r.status_code in RETRYABLE_STATUS:
                    last = LLMError(f"http_{r.status_code}", self._safe_error(r), retryable=True, status=r.status_code)
                elif r.status_code >= 400:
                    raise LLMError(f"http_{r.status_code}", self._safe_error(r), status=r.status_code)
                else:
                    return self._parse(r, attempt, t0)
            if attempt <= self.max_retries:
                time.sleep(min(8.0, 0.5 * 2 ** (attempt - 1)))
        assert last is not None
        raise last

    def _parse(self, r: httpx.Response, attempt: int, t0: float) -> GenerationResult:
        try:
            body = r.json()
            choice = body["choices"][0]
            text = choice["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError("bad_response", "The language model returned an unexpected response") from exc
        usage = body.get("usage") or {}
        return GenerationResult(text=text, model=body.get("model", self.model), input_tokens=usage.get("prompt_tokens"),
                                output_tokens=usage.get("completion_tokens"), finish_reason=choice.get("finish_reason"),
                                latency_ms=(time.perf_counter() - t0) * 1000, attempts=attempt)

    def stream(self, req: GenerationRequest, cancel: threading.Event | None = None) -> Iterator[str]:
        payload = req.payload(self.model, stream=True)
        try:
            with self._client.stream("POST", "/chat/completions", json=payload, headers=self._headers()) as r:
                if r.status_code >= 400:
                    r.read()
                    raise LLMError(f"http_{r.status_code}", self._safe_error(r), status=r.status_code)
                for line in r.iter_lines():
                    if cancel is not None and cancel.is_set():
                        raise LLMError("cancelled", "Request cancelled")
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        delta = json.loads(data)["choices"][0].get("delta", {}).get("content")
                    except (ValueError, KeyError, IndexError):
                        continue
                    if delta:
                        yield delta
        except httpx.TimeoutException as exc:
            raise LLMError("timeout", "The language model did not answer in time", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise LLMError("unreachable", f"The language model endpoint is unreachable ({type(exc).__name__})", retryable=True) from exc

    # ------------------------------------------------------------------ tokens, health
    def count_tokens(self, messages: list[ChatMessage]) -> TokenCount:
        """Exact content tokens when the runtime exposes a tokenizer (llama.cpp `/tokenize`), otherwise
        the UTF-8 upper bound. Chat-template tokens are always covered by fixed allowances."""
        if self.tokenize_url:
            try:
                total = REQUEST_OVERHEAD_TOKENS
                for m in messages:
                    r = self._client.post(self.tokenize_url, json={"content": m.content}, headers=self._headers(), timeout=15)
                    r.raise_for_status()
                    total += len(r.json()["tokens"]) + MESSAGE_OVERHEAD_TOKENS
                return TokenCount(total, "model tokenizer endpoint + template allowance", exact=False)
            except (httpx.HTTPError, KeyError, ValueError):
                pass
        return utf8_upper_bound(messages)

    def list_models(self) -> list[str]:
        r = self._client.get("/models", headers=self._headers(), timeout=10)
        r.raise_for_status()
        return [m.get("id") for m in r.json().get("data", []) if m.get("id")]

    def health(self, check_remote: bool = True) -> dict[str, Any]:
        if not check_remote:
            return {"status": "configured"}
        try:
            models = self.list_models()
        except httpx.HTTPError as exc:
            return {"status": "error", "error": type(exc).__name__}
        return {"status": "ok" if self.model in models else "model_missing", "models": models[:20]}

    def info(self) -> dict[str, Any]:
        return {**super().info(), "endpoint": self.base_url, "token_counting": "tokenizer endpoint" if self.tokenize_url
                else "utf8_bytes_upper_bound", "authenticated": bool(self._api_key)}


class OpenAIProvider(OpenAICompatibleProvider):
    """External OpenAI API (Chat Completions). Disabled unless ALLOW_EXTERNAL_LLM=true and a key and
    model are configured. Model names are not hard-coded: the administrator sets EXTERNAL_LLM_MODEL."""

    name = "openai"

    def __init__(self, *, api_key: str, model: str, base_url: str = "https://api.openai.com/v1", context_window: int = 8192,
                 timeout_s: float = 120.0, max_retries: int = 2, transport: httpx.BaseTransport | None = None):
        if not api_key:
            raise ValueError("an API key is required for the external provider")
        super().__init__(base_url=base_url, model=model, destination="external", context_window=context_window,
                         timeout_s=timeout_s, max_retries=max_retries, api_key=api_key, transport=transport)
