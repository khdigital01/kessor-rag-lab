# Privacy and AI governance

KESSOR RAG Lab is designed for local processing. This page lists what is stored, for how long, who can
see it, and how to export or delete it. Values are the defaults in `packages/shared/config.py`;
all are configurable.

## What is stored

| Data | Where | Retention (default) | Visible to |
|---|---|---|---|
| Original files | object storage (`originals/`) | until deleted + `DOCUMENT_PURGE_AFTER_DAYS` (30; 0 in development) | users who can see the document |
| Extracted text, chunks, revisions, vectors | PostgreSQL | as above; vectors and published revisions removed immediately on delete | same, via RLS |
| Search Lab runs (query text, results) | `search_test_runs` | `SEARCH_LOG_RETENTION_DAYS` (180), except runs belonging to evaluations | the user; exports re-check access |
| Chat / preview traces | `rag_requests` | `SEARCH_LOG_RETENTION_DAYS` (180) | the requesting user; auditors (`audit.read`) |
| Question text in traces | not stored by default (SHA-256 + length only) | — | only with `LLM_DIAGNOSTIC_LOGGING=true` |
| Prompts and model answers | not stored | — | — |
| Audit events | `audit_events` (append-only for runtime roles) | `AUDIT_RETENTION_DAYS` (730) | auditors |
| Application logs | container logs | host log rotation | operators; no document text, queries or prompts |

## Deletion

* Deleting a document removes it from search immediately (vectors deleted, published revisions
  cleared); the purge job removes objects, extracted text and chunks after the purge delay.
* Deleting a knowledge base deletes its documents the same way.
* Retention jobs (`worker.maintenance.retention_cleanup`, daily 02:30) remove old search runs, chat
  traces, discarded drafts and expired audit events.
* Backups (`backups/`) keep deleted data until the backup itself is deleted: align backup retention
  with your deletion policy.

## Export

Search runs can be exported (`/api/v1/search/runs/{id}/export`, access re-checked at export time,
audited). Documents can be downloaded by authorized users. A full organization export is not
implemented; use `make backup` (operator) for portability.

## Consent and external providers

No consent flow exists because nothing is sent to third parties by default. Before enabling an
external LLM, follow [EXTERNAL_LLM_POLICY.md](EXTERNAL_LLM_POLICY.md); the Ask page shows a
destination banner for every mode (external: "Leaves your infrastructure: if policy allows, the
redacted prompt is sent to an external provider.") and the Prompt Preview shows exactly what
would be sent.

## Governance policies (configurable)

| Policy | Mechanism |
|---|---|
| Data classification | [DATA_CLASSIFICATION.md](DATA_CLASSIFICATION.md) |
| Retention and deletion | settings above |
| External provider usage | `ALLOW_EXTERNAL_LLM`, `llm.external`, gateway policy |
| Model approval | pinned model revisions, model inventory (`security/model-inventory.json`), no remote code |
| Audit retention | `AUDIT_RETENTION_DAYS` |
| Incident response | [../../security/policies/incident-response.md](../../security/policies/incident-response.md) |
| Access reviews | quarterly review of roles, clearances, `llm.*` permissions (Admin → Users) |

KESSOR RAG Lab makes no compliance or certification claim. Controls are described with the tests that
verify them; a formal assessment is the operator's responsibility.

## Khmer (សេចក្ដីសង្ខេប)

KESSOR RAG Lab ដំណើរការទិន្នន័យនៅលើម៉ាស៊ីនរបស់អ្នកផ្ទាល់។ សំណួរមិនត្រូវបានរក្សាទុកជាអត្ថបទទេ
(មានតែ SHA-256)។ ចម្លើយ និង prompt មិនត្រូវបានរក្សាទុកទេ។ ការលុបឯកសារ ដកវាចេញពីការស្វែងរកភ្លាមៗ។
