# Incident response (outline)

A starting point for operators. Adapt contacts and timelines to your organization.

| Situation | Immediate action | Follow-up |
|---|---|---|
| Suspected data sent to an external LLM | set `RAG_ALLOW_EXTERNAL_LLM=false` and `make restart`; revoke the provider API key | find requests with `external_transmission=true` in `rag_requests` / `llm.chat` audit events; contact the provider about deletion; review classifications |
| Leaked credential (repository, logs, document) | rotate it (`make secrets` for production secrets); invalidate sessions | `make secrets-scan`; remove from history if committed; review audit events for use |
| Malware detected | the file is already quarantined and never parsed | check the uploader's other uploads; update ClamAV signatures |
| Cross-tenant or above-clearance access suspected | disable affected accounts; export audit events | reproduce with the access-control tests; review RLS policy changes |
| Prompt injection discovered in a document | set `RAG_LLM_INJECTION_ACTION=exclude` (rag-api env) or exclude the chunk | review the document source; re-classify |
| Critical vulnerability in a running image | `make release-build` + `make release-gate`; redeploy | add a dated exception only if no fix exists and the component is not reachable |

Evidence sources: `audit_events` (append-only), `rag_requests`, `processing_events`, container logs
(no document text), backups (`make backup`).
