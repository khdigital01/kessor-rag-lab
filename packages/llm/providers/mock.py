"""Deterministic test double. It is not a language model and never contacts anything.

It records every payload it receives (`received`), so tests can assert exactly what would have
left the platform. Its answer quotes the first sentence of the first source and cites it.
"""
from __future__ import annotations

import re
import threading
import time
from collections.abc import Iterator

from ..types import MESSAGE_OVERHEAD_TOKENS, REQUEST_OVERHEAD_TOKENS, ChatMessage, GenerationRequest, GenerationResult, LLMError, TokenCount
from .base import LLMProvider

_SOURCE = re.compile(r'<source id="(S\d+)"[^>]*>\n(.*?)\n</source>', re.S)


class MockProvider(LLMProvider):
    name = "mock"

    def __init__(self, *, model: str = "mock-echo", destination: str = "local", context_window: int = 8192,
                 fail_with: str | None = None, answer: str | None = None):
        super().__init__(model=model, destination=destination, context_window=context_window)
        self.fail_with = fail_with
        self.answer = answer
        self.received: list[dict] = []
        self._lock = threading.Lock()

    def generate(self, req: GenerationRequest, cancel: threading.Event | None = None) -> GenerationResult:
        t0 = time.perf_counter()
        with self._lock:
            self.received.append(req.payload(self.model))
        if cancel is not None and cancel.is_set():
            raise LLMError("cancelled", "Request cancelled")
        if self.fail_with:
            raise LLMError(self.fail_with, f"mock provider configured to fail with {self.fail_with}", retryable=False)
        if self.answer is not None:
            text = self.answer
        else:
            user = next((m.content for m in reversed(req.messages) if m.role == "user"), "")
            sources = _SOURCE.findall(user)
            if sources:
                sid, body = sources[0]
                first = re.split(r"(?<=[.!?។])\s", body.strip(), maxsplit=1)[0]
                text = f"According to the retrieved source, {first} [{sid}]"
            else:
                text = "The provided sources do not contain enough information to answer."
        return GenerationResult(text=text, model=self.model, input_tokens=self.count_tokens(req.messages).tokens,
                                output_tokens=len(text.split()), finish_reason="stop",
                                latency_ms=(time.perf_counter() - t0) * 1000)

    def stream(self, req: GenerationRequest, cancel: threading.Event | None = None) -> Iterator[str]:
        words = self.generate(req, cancel).text.split(" ")
        for i, w in enumerate(words):
            if cancel is not None and cancel.is_set():
                raise LLMError("cancelled", "Request cancelled")
            yield w if i == 0 else " " + w

    def count_tokens(self, messages: list[ChatMessage]) -> TokenCount:
        n = REQUEST_OVERHEAD_TOKENS + sum(len(m.content.split()) + MESSAGE_OVERHEAD_TOKENS for m in messages)
        return TokenCount(n, "mock whitespace tokenizer (exact for the mock)", exact=True)

    def health(self, check_remote: bool = True) -> dict:
        return {"status": "ok", "note": "test double, not a language model"}
