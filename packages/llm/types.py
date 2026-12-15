"""Shared types for the LLM layer."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["system", "user", "assistant"]
MODES = ("retrieval_only", "local_llm", "external_llm")
DESTINATION_BY_MODE = {"retrieval_only": "none", "local_llm": "local", "external_llm": "external"}

# Allowance for chat-template tokens around each message and the reply primer. Used only with
# counting methods that cannot see the template (see TokenCount.method).
MESSAGE_OVERHEAD_TOKENS = 8
REQUEST_OVERHEAD_TOKENS = 16


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str

    def as_dict(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


@dataclass(frozen=True)
class TokenCount:
    tokens: int
    method: str     # how the number was obtained, shown in the prompt preview
    exact: bool     # False means a guaranteed upper bound, never an average-based estimate


@dataclass
class GenerationRequest:
    messages: list[ChatMessage]
    max_output_tokens: int
    temperature: float = 0.0
    request_id: str = ""

    def payload(self, model: str, stream: bool = False) -> dict[str, Any]:
        """The exact JSON body sent to an OpenAI-compatible endpoint (and recorded by the mock)."""
        return {
            "model": model,
            "messages": [m.as_dict() for m in self.messages],
            "max_tokens": self.max_output_tokens,
            "temperature": self.temperature,
            "stream": stream,
        }


@dataclass
class GenerationResult:
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    finish_reason: str | None = None
    latency_ms: float = 0.0
    attempts: int = 1


class LLMError(RuntimeError):
    """A provider failure. `code` is safe to show to users; provider responses are not echoed."""

    def __init__(self, code: str, message: str, retryable: bool = False, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.status = status


@dataclass
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    input_token_method: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                "input_token_method": self.input_token_method}


@dataclass
class Stage:
    name: str
    status: str = "ok"          # ok | skipped | denied | error
    ms: float = 0.0
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"stage": self.name, "status": self.status, "ms": round(self.ms, 2), **({"detail": self.detail} if self.detail else {})}
