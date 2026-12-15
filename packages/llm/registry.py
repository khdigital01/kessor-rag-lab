"""Build the configured provider for a mode. A mode maps to exactly one destination: there is no
fallback from the local model to an external one (or the other way round)."""
from __future__ import annotations

from typing import Any

from .gateway import POLICY_MATRIX, GatewayConfig
from .providers import LLMProvider, MockProvider, OpenAICompatibleProvider, OpenAIProvider
from .types import DESTINATION_BY_MODE


class ProviderNotConfigured(RuntimeError):
    def __init__(self, mode: str, reason: str):
        super().__init__(reason)
        self.mode = mode
        self.reason = reason


def gateway_config(s: Any) -> GatewayConfig:
    return GatewayConfig(
        allow_external=s.allow_external_llm,
        external_allow_internal=s.llm_external_allow_internal,
        local_allow_restricted=s.llm_local_allow_restricted,
        question_default_classification=s.llm_question_default_classification,
        local_redact_personal=s.llm_local_redact_personal,
        internal_domain_suffixes=tuple(x.strip().lower() for x in s.llm_internal_domain_suffixes.split(",") if x.strip()),
        customer_id_patterns=tuple(x.strip() for x in s.llm_customer_id_patterns.split(",") if x.strip()),
        injection_action=s.llm_injection_action,
    )


def build_provider(mode: str, s: Any) -> LLMProvider:
    """The provider for `mode`, or ProviderNotConfigured. Never returns a provider of another destination."""
    if mode == "local_llm":
        kind = s.local_llm_provider
        if kind == "none":
            raise ProviderNotConfigured(mode, "No local model is configured (LOCAL_LLM_PROVIDER=none)")
        if kind == "mock":
            if s.is_production:
                raise ProviderNotConfigured(mode, "The mock provider is not allowed in production")
            return MockProvider(destination="local", context_window=s.local_llm_context_tokens)
        if not (s.local_llm_base_url and s.local_llm_model):
            raise ProviderNotConfigured(mode, "Set LOCAL_LLM_BASE_URL and LOCAL_LLM_MODEL to use a local model")
        return OpenAICompatibleProvider(base_url=s.local_llm_base_url, model=s.local_llm_model, destination="local",
                                        context_window=s.local_llm_context_tokens, timeout_s=s.llm_timeout_s,
                                        max_retries=s.llm_max_retries, tokenize_url=s.local_llm_tokenize_url or None)
    if mode == "external_llm":
        if not s.allow_external_llm:
            raise ProviderNotConfigured(mode, "External language models are disabled (ALLOW_EXTERNAL_LLM=false)")
        if s.external_llm_provider == "mock":
            if s.is_production:
                raise ProviderNotConfigured(mode, "The mock provider is not allowed in production")
            return MockProvider(destination="external", model="mock-external", context_window=s.external_llm_context_tokens)
        if not (s.external_llm_api_key and s.external_llm_model):
            raise ProviderNotConfigured(mode, "Set EXTERNAL_LLM_MODEL and EXTERNAL_LLM_API_KEY(_FILE) to use the external provider")
        return OpenAIProvider(api_key=s.external_llm_api_key, model=s.external_llm_model, base_url=s.external_llm_base_url,
                              context_window=s.external_llm_context_tokens, timeout_s=s.llm_timeout_s,
                              max_retries=s.llm_max_retries)
    raise ProviderNotConfigured(mode, f"Mode '{mode}' does not use a language model")


def effective_window(s: Any, provider: LLMProvider | None) -> tuple[int, list[str]]:
    """Context window actually used, and configuration warnings."""
    warnings = []
    window = s.llm_max_context_tokens
    if provider is not None and provider.context_window < window:
        warnings.append(f"LLM_MAX_CONTEXT_TOKENS ({window}) exceeds the model's configured window "
                        f"({provider.context_window}); the smaller value is used")
        window = provider.context_window
    if s.llm_reserved_output_tokens >= window // 2:
        warnings.append("LLM_RESERVED_OUTPUT_TOKENS uses half or more of the context window")
    return window, warnings


def overview(s: Any) -> dict[str, Any]:
    """Configuration summary for the UI. Contains no credentials."""
    modes = []
    for mode in ("retrieval_only", "local_llm", "external_llm"):
        entry: dict[str, Any] = {"mode": mode, "destination": DESTINATION_BY_MODE[mode]}
        if mode == "retrieval_only":
            entry.update(available=True, provider=None)
        else:
            try:
                p = build_provider(mode, s)
                window, warnings = effective_window(s, p)
                entry.update(available=s.llm_enabled, provider=p.info(), effective_context_tokens=window, warnings=warnings,
                             test_double=p.name == "mock")
                if not s.llm_enabled:
                    entry["reason"] = "LLM_ENABLED=false"
            except ProviderNotConfigured as exc:
                entry.update(available=False, provider=None, reason=exc.reason)
        modes.append(entry)
    return {
        "llm_enabled": s.llm_enabled,
        "default_mode": s.llm_mode if s.llm_enabled else "retrieval_only",
        "allow_external_llm": s.allow_external_llm,
        "modes": modes,
        "final_top_k": s.llm_final_top_k,
        "max_context_tokens": s.llm_max_context_tokens,
        "reserved_output_tokens": s.llm_reserved_output_tokens,
        "min_evidence_similarity": s.llm_min_evidence_similarity,
        "injection_action": s.llm_injection_action,
        "question_default_classification": s.llm_question_default_classification,
        "policy_matrix": POLICY_MATRIX,
        "fallback": "never: a failed local model returns an error and the retrieved evidence",
    }
