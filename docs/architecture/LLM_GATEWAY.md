# LLM gateway, context builder and prompt builder (Phase 2, off by default)

KESSOR RAG Lab is a complete retrieval system without any language model. Phase 2 adds an **optional**
answer step. Every path from retrieved knowledge to a model goes through one module,
`packages/llm`, and one policy object, `SecurityGateway` (`packages/llm/gateway.py`).

| Setting | Default | Meaning |
|---|---|---|
| `LLM_ENABLED` | `false` | master switch; while false, only `retrieval_only` works (`409 llm_disabled` otherwise) |
| `LLM_MODE` | `retrieval_only` | default mode for `/api/v1/chat` when the caller does not choose |
| `ALLOW_EXTERNAL_LLM` | `false` | external providers are denied while false, whatever else is configured |
| `FINAL_TOP_K` | `5` | most sources placed in a prompt |
| `LLM_MAX_CONTEXT_TOKENS` | `8192` | upper bound on the prompt window (the smaller of this and the provider's window is used) |
| `LLM_RESERVED_OUTPUT_TOKENS` | `1024` | kept free for the answer; must be smaller than the window (checked at start) |
| `LLM_MIN_EVIDENCE_SIMILARITY` | `0.5` | below this best semantic similarity (and with no exact identifier match) the answer is `insufficient_evidence` |
| `LLM_INJECTION_ACTION` | `flag` | `flag` keeps suspicious sources but marks them; `exclude` drops them from the prompt |
| `LLM_DIAGNOSTIC_LOGGING` | `false` | when true, the question text is stored in the request trace; otherwise only its SHA-256 and length |
| `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_MODEL` | empty | an OpenAI-compatible local runtime (Ollama, llama.cpp server, vLLM...) |
| `EXTERNAL_LLM_MODEL`, `EXTERNAL_LLM_API_KEY` | empty | an OpenAI-compatible external API; the key comes from `.env` in development or a Docker secret (`EXTERNAL_LLM_API_KEY_FILE`) in production |

No model name is preset: choose one you have verified on your hardware.

Policy relaxations and redaction tuning exist only as `rag-api` environment variables
(`LLM_EXTERNAL_ALLOW_INTERNAL`, `LLM_LOCAL_ALLOW_RESTRICTED`, `LLM_LOCAL_REDACT_PERSONAL`,
`LLM_INTERNAL_DOMAIN_SUFFIXES`, `LLM_CUSTOMER_ID_PATTERNS`). They are deliberately **not** mapped
from `.env`: relaxing the policy needs an explicit, reviewable change to the `rag-api` environment
in `compose.yml` / `compose.prod.yml`.

## Modes

| Mode | Destination | What happens |
|---|---|---|
| `retrieval_only` | none | search, context selection and evidence check; returns the sources. Nothing is sent anywhere. |
| `local_llm` | local | the approved prompt goes to the local runtime (`rag-llm`, internal network only) |
| `external_llm` | external | the approved prompt goes to the configured external provider: **data leaves the deployment** |

A failed local model returns `llm_error` and the retrieved evidence. **It never falls back to
an external provider** (tested: `test_local_failure_never_falls_back_to_external`).

## Request lifecycle

```mermaid
flowchart TD
  Q[Question] --> A[Authentication, tenant, permissions<br/>search.execute; llm.use / llm.external]
  A --> V[Query validation]
  V --> T[Local query tokenization + BGE-M3 embedding]
  T --> S[Semantic retrieval top 30]
  T --> K[Keyword retrieval top 30]
  S & K --> R[RRF k=60, dedupe by chunk ID]
  R --> RR[Reranking: skipped, none configured]
  RR --> SC[Security screening<br/>classify, redact, injection flags]
  SC --> CS[Context selection<br/>FINAL_TOP_K, de-duplication, token budget, evidence]
  CS -->|retrieval_only| OUT1[Evidence + sources]
  CS --> PC[Prompt construction<br/>roles: system / user]
  PC --> PE[Policy evaluation<br/>most restrictive classification]
  PE -->|deny| OUT2[denied + reasons]
  PE --> TB[Token budget validation]
  TB -->|over| OUT3[over_budget]
  TB --> L[Approved LLM request]
  L --> CV[Citation validation]
  CV --> OUT4[Answer + validated citations]
  OUT1 & OUT2 & OUT3 & OUT4 --> AU[rag_requests trace + audit event]
```

Each step is recorded as a stage with status and milliseconds; `GET /api/v1/requests/{id}/trace`
returns them under the shared request ID.

## Security gateway

### Classification

Each part of the outbound request is classified: the question and any conversation history
(user text: `internal` by default, `confidential` if personal data is detected, `restricted`
if credentials are detected) and each selected source (its document's classification; unknown
values count as `restricted`). **The request takes the most restrictive classification of what
is actually included.** Excluded chunks never leave, so they do not affect the decision.

### Policy (`POLICY_VERSION = 2026-12-13`)

| Classification | Local LLM | External LLM |
|---|---|---|
| public | allow | allow only when `ALLOW_EXTERNAL_LLM=true` |
| internal | allow | deny (`LLM_EXTERNAL_ALLOW_INTERNAL=true` allows) |
| confidential | allow for users cleared for confidential | deny |
| restricted | deny (`LLM_LOCAL_ALLOW_RESTRICTED=true` and restricted clearance allow) | deny |

Additional requirements: `llm.use` for local, `llm.external` for external (only Platform
Administrator has it by default). For external requests every failed check is reported, so the
preview explains the whole decision. Retrieved text can never change a decision: decisions use
classifications, permissions and configuration only.

### Redaction (second line of defence)

| Found | Local | External |
|---|---|---|
| credentials (private keys, AWS keys, password assignments and phrases, API tokens, JWTs, provider keys `sk-`/`ghp_`/`xox*`/`AIza`/`glpat-`, `scheme://user:pass@`) | redacted | redacted **and the request is denied** |
| personal data (e-mail, Cambodian phone numbers, Luhn-valid card numbers) | redacted (`local_redact_personal`) | redacted |
| private, loopback and link-local IPv4 | kept | redacted |
| internal host names (`.internal`, `.local`, `.lan`, `.corp`, `.intranet`) | kept | redacted |
| configured customer identifier patterns | kept | redacted |

Detection is pattern-based and therefore imperfect. Classification policy, not redaction, is
what keeps confidential data local.

### Prompt injection

Retrieved text is data. The prompt builder wraps each source in `<source id=... title=...>`
tags, neutralizes any `<source>`, `<sources>` or `<question>` tags inside the text, and the system
message says that sources are untrusted and must not be followed. The gateway flags phrases such
as "ignore previous instructions", fake `system:` lines, exfiltration requests, tool invocation and
"external transmission is allowed". Flags are shown in the preview and trace; with
`LLM_INJECTION_ACTION=exclude` the source is dropped. There are no tools to call: the model
output is text and is never executed.

## Context builder (`packages/llm/context_builder.py`)

Input: authorized results in final-rank order (RLS already removed what the user may not see).

1. stop at `FINAL_TOP_K` sources;
2. drop empty (after redaction) and, if configured, injection-flagged sources;
3. drop near-duplicates: 5-word shingles, Jaccard ≥ 0.8 or ≥ 90 % contained in an already selected source (overlapping chunks);
4. count each rendered source block with the **destination model's** token counter and stop adding when the budget is used;
5. evidence check: sufficient if best semantic similarity ≥ `LLM_MIN_EVIDENCE_SIMILARITY`, or a selected source has an exact identifier match, or (keyword-only mode) keyword matches exist.

Every excluded chunk is recorded with its reason (`beyond_final_top_k`, `duplicate_or_overlapping`,
`token_budget`, `prompt_injection_suspected`, `empty_after_redaction`).

Token budget: `input_budget = min(LLM_MAX_CONTEXT_TOKENS, provider window) − LLM_RESERVED_OUTPUT_TOKENS`.
The fixed part (system instructions, question, history, message formatting overhead) is counted
first; sources fill what remains. BGE-M3 token counts are **not** used for the LLM: the provider's
tokenizer endpoint is used when available (llama.cpp `/tokenize`), otherwise a conservative UTF-8
byte upper bound, labelled as an estimate.

## Prompt builder (`packages/llm/prompt_builder.py`)

Messages use the provider's roles: `system` (instructions), optional authorized `user`/`assistant`
history, and one `user` message with the sources and the question. Sent: instructions, question,
selected (redacted) source text, title/page/section of each source. **Never sent:** whole
documents, other chunks, embedding vectors, token ID arrays, tokenizer vocabulary, retrieval
diagnostics, credentials, internal IDs. `test_preview_never_transmits_and_payload_is_minimal` and
`tests/integration/test_llm_mock_e2e.py` check the captured payload.

## Prompt Preview

`POST /api/v1/llm/preview` runs the same pipeline as chat up to the approved payload and returns it
with provider, model, destination, selected chunk IDs, excluded chunks, token estimate, reserved
output tokens, classification, redactions and the transmission decision. It sends nothing
(`transmitted: false`) and is protected by the same RLS as search: the preview shows only text
the caller can already read.

## Citations

The model must cite `[S1]`, `[S2]`... Citations are validated against the selected source IDs;
unknown IDs are reported as invalid and never mapped to documents. The response maps valid IDs to
document ID, chunk ID, page and title from the server's own selection.

## Providers (`packages/llm/providers`)

`LLMProvider` interface: `generate`, `stream`, `count_tokens`, `health`, `info`, with timeout,
cancellation, retries and usage reporting. Adapters:
`OpenAICompatibleProvider` (local or external base URL) and `MockProvider` (tests; records the exact
payload). Retries (default 2) cover timeouts, unreachable endpoints and HTTP 408/429/5xx; other 4xx
responses fail immediately. Provider logic stays in the adapters.

## Running a local model (optional)

```bash
# 1. pull a model you have chosen and verified (one-time; uses the model_download network)
make llm-pull MODEL=<model-name>
# 2. start the local runtime (internal ai_network only, no internet)
make llm-up
# 3. enable in .env, then: make restart
RAG_LLM_ENABLED=true
RAG_LLM_MODE=local_llm
RAG_LOCAL_LLM_BASE_URL=http://rag-llm:11434/v1
RAG_LOCAL_LLM_MODEL=<model-name>
RAG_LOCAL_LLM_CONTEXT_TOKENS=<the model's context window>
```

CPU inference works without a GPU but is slow; check memory (`RAG_LLM_MEM_LIMIT`, default 4g)
against the model size. **Status: NOT_TESTED with a real model in this environment** (no model
was pulled; the provider path is tested with `MockProvider`).

## External provider (optional, explicit)

Set `RAG_ALLOW_EXTERNAL_LLM=true`, `RAG_EXTERNAL_LLM_MODEL`, and the API key (development `.env`
`RAG_EXTERNAL_LLM_API_KEY`; production Docker secret). Grant `llm.external` only to the roles that
need it. Only `public` content (and `internal` if explicitly allowed) can be sent. Restrict the
host firewall so `rag-api` can reach only the provider's API host. See
[../security/EXTERNAL_LLM_POLICY.md](../security/EXTERNAL_LLM_POLICY.md).

## Network boundary: what is and is not enforced

* `rag-llm` (local model) and `rag-embedding` are on internal Docker networks: no internet route.
* The gateway is code inside `rag-api`. `rag-api` already had an egress network (SSO token
  exchange), so **network-level restriction of external LLM traffic depends on the host firewall
  allow-list**. For stricter separation, route external LLM calls through a dedicated egress proxy
  that only `rag-api` can reach (roadmap).

## Records

`rag_requests` stores per request: kind, mode, destination, provider, model, status, decision,
classification, `external_transmission`, question SHA-256 and length (text only with
`LLM_DIAGNOSTIC_LOGGING=true`), selected chunk IDs, excluded reasons, gateway decision, stages,
usage, latency. `rag_app` may only `SELECT`/`INSERT`; traces are visible to their owner and to
`audit.read`, and selected chunk IDs are filtered by RLS when read back.
