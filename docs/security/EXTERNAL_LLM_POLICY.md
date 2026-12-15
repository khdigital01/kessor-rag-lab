# External LLM policy

Default: **no external language model**. `LLM_ENABLED=false`, `LLM_MODE=retrieval_only`,
`ALLOW_EXTERNAL_LLM=false`. KESSOR RAG Lab is fully usable without any model.

## When an external model may be used

All of the following must be true for each request (enforced by `SecurityGateway.decide`):

1. `ALLOW_EXTERNAL_LLM=true` and an external model is configured (`EXTERNAL_LLM_MODEL`, API key as a
   secret).
2. The user's role has `llm.external` (by default only Platform Administrator).
3. No credentials are detected anywhere in the request (question, history, selected sources). Redaction
   is not trusted for external transmission: a detected credential denies the request.
4. The request's classification (most restrictive part) is `public`. `internal` is allowed only if
   `LLM_EXTERNAL_ALLOW_INTERNAL=true` is set explicitly in the `rag-api` environment (not exposed in `.env`).
5. The user asked for `external_llm` explicitly. There is no automatic routing and **no fallback**
   from a failed local model to an external one.

What is sent: system instructions, the question, and up to `FINAL_TOP_K` redacted source excerpts
with title/page/section. Private IPs, internal host names and configured customer identifiers are
redacted for external destinations. Never sent: whole documents, vectors, token IDs, vocabulary,
retrieval diagnostics, credentials.

## Before enabling (approval checklist)

- [ ] Data owner approval for sending `public` (and, if chosen, `internal`) content to the provider.
- [ ] Provider terms reviewed: data use for training, retention period, logging, sub-processors,
      region of processing, deletion on request.
- [ ] Model name verified against the provider's current documentation (none is preset).
- [ ] API key stored as a Docker secret (`EXTERNAL_LLM_API_KEY_FILE`); never in Git or `.env` on servers.
- [ ] Host firewall: `rag-api` may reach only the provider's API host on 443 (in addition to SSO).
- [ ] `llm.external` granted only to the roles that need it; access reviewed quarterly.
- [ ] Prompt Preview used to check representative payloads before go-live.
- [ ] Classification of knowledge bases reviewed: anything labelled `public` may leave.

## What external processing means

| Term | Meaning for KESSOR RAG Lab |
|---|---|
| Local processing | tokenization, embedding, retrieval, context building and the optional local LLM run on your Docker host; no data leaves it |
| External inference | the approved payload is sent over HTTPS to the provider and processed on its infrastructure |
| Provider data retention | the provider may store prompts and outputs (logs, abuse monitoring) under its terms; KESSOR RAG Lab cannot delete them |
| Data residency | where the provider processes and stores data; set by the provider and contract, not by KESSOR RAG Lab |
| Data sovereignty | which jurisdiction's law applies to the data; sending it abroad can change this |

External API processing does **not** keep data local. KESSOR RAG Lab makes no compliance or certification
claim for any provider.

## Monitoring

Every request records mode, destination, decision, reasons, classification, redaction counts and
`external_transmission` in `rag_requests` and an `llm.chat`/`llm.preview` audit event. The Security
page (`/admin/security`) shows external transmissions, blocked requests and redaction events for the
last 30 days. Requests answered by the test `MockProvider` are counted separately.
