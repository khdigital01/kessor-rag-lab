"""Phase 2: provider-independent answer generation behind a mandatory security gateway.

Modules:
  types            messages, requests, results, errors
  providers/*      LLM adapters (mock test double, OpenAI-compatible local endpoint, OpenAI external)
  registry         builds the configured provider for a mode; never falls back to another destination
  context_builder  selects authorized chunks within the destination model's token budget
  prompt_builder   system + user messages with retrieved text isolated as untrusted data
  gateway          classification, policy, redaction and prompt-injection screening
  pipeline         the request lifecycle used by the API (prepare -> approve -> generate -> cite)

Defaults keep the platform retrieval-only: LLM_ENABLED=false, LLM_MODE=retrieval_only,
ALLOW_EXTERNAL_LLM=false.
"""
