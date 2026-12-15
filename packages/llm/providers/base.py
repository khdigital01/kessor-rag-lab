"""Provider interface."""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Any

from ..types import (
    MESSAGE_OVERHEAD_TOKENS,
    REQUEST_OVERHEAD_TOKENS,
    ChatMessage,
    GenerationRequest,
    GenerationResult,
    TokenCount,
)


def utf8_upper_bound(messages: list[ChatMessage]) -> TokenCount:
    """Upper bound on input tokens for any byte-level BPE or SentencePiece tokenizer.

    Every token of such a tokenizer covers at least one UTF-8 byte of the text, so the byte
    length bounds the token count; template tokens are covered by fixed per-message and
    per-request allowances. This is a conservative bound used only when the destination model
    offers no tokenizer endpoint. It is never presented as an exact count.
    """
    total = REQUEST_OVERHEAD_TOKENS + sum(len(m.content.encode("utf-8")) + MESSAGE_OVERHEAD_TOKENS for m in messages)
    return TokenCount(total, "utf8_bytes_upper_bound", exact=False)


class LLMProvider(ABC):
    """One configured model at one destination ("local" or "external")."""

    name: str = "base"

    def __init__(self, *, model: str, destination: str, context_window: int):
        if destination not in ("local", "external"):
            raise ValueError("destination must be 'local' or 'external'")
        if context_window < 512:
            raise ValueError("context_window looks wrong (< 512 tokens)")
        self.model = model
        self.destination = destination
        self.context_window = context_window

    @abstractmethod
    def generate(self, req: GenerationRequest, cancel: threading.Event | None = None) -> GenerationResult: ...

    def stream(self, req: GenerationRequest, cancel: threading.Event | None = None) -> Iterator[str]:
        """Default streaming: one chunk with the whole answer."""
        yield self.generate(req, cancel).text

    @abstractmethod
    def count_tokens(self, messages: list[ChatMessage]) -> TokenCount: ...

    def health(self, check_remote: bool = True) -> dict[str, Any]:
        return {"status": "unknown"}

    def list_models(self) -> list[str]:
        return [self.model]

    def info(self) -> dict[str, Any]:
        """Public description. Never contains credentials or headers."""
        return {"provider": self.name, "model": self.model, "destination": self.destination,
                "context_window": self.context_window}
