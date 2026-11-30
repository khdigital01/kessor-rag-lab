# Database

PostgreSQL 17 with pgvector 0.8.7 and pg_trgm. Schema and policies are created by Alembic
migrations in `infra/migrations` (SQL in `infra/migrations/sql`). All primary keys are UUIDs;
all timestamps are `timestamptz` in UTC.

## Roles

| Role | Used by | Privileges |
|---|---|---|
| `postgres` | initialization, backups | superuser (never used by the application) |
| `rag_migrator` | `rag-migrate`, seeds | owns the schema; runs migrations |
| `rag_app` | `rag-api` | DML on application tables, `SELECT`/`INSERT` only on `audit_events`; **RLS with document-level authorization** |
| `rag_worker` | `rag-worker`, `rag-scheduler` | DML on application tables; **RLS with organization isolation** |
| `keycloak` | `rag-keycloak` | owns the separate `keycloak` database |

None of the runtime roles is `SUPERUSER` or `BYPASSRLS` (verified by `tests/integration/test_services.py`).

## Tables

| Area | Tables |
|---|---|
| Identity | `organizations`, `users`, `memberships`, `membership_roles`, `roles`, `permissions`, `role_permissions` |
| Knowledge | `knowledge_bases`, `knowledge_base_permissions`, `documents`, `document_versions`, `document_acls`, `document_sections`, `chunking_configurations`, `chunk_sets`, `document_chunks`, `chunk_revisions` |
| Embeddings | `embedding_models`, `chunk_embeddings` (`vector(1024)`), `embedding_jobs` |
| Processing | `connectors`, `connector_sync_runs`, `ingestion_jobs`, `processing_events` |
| Evaluation | `evaluation_datasets`, `evaluation_queries`, `relevance_judgments`, `evaluation_runs`, `search_test_runs`, `search_test_results` |
| Administration | `audit_events` (append-only), `system_settings` |

`membership_roles`, `chunk_sets` and `evaluation_runs` were added to the requested list: a
membership can hold several roles, chunk sets give previews/drafts/published versions their own
identity, and evaluation runs keep metric history.

```mermaid
erDiagram
  organizations ||--o{ knowledge_bases : owns
  knowledge_bases ||--o{ documents : contains
  documents ||--o{ document_versions : "has versions"
  documents ||--o{ document_acls : "restricted by"
  document_versions ||--o{ document_sections : "has"
  document_versions ||--o{ chunk_sets : "chunked into"
  chunk_sets ||--o{ document_chunks : contains
  document_chunks ||--o{ chunk_revisions : "revised as"
  chunk_revisions ||--o{ chunk_embeddings : "embedded as"
  embedding_models ||--o{ chunk_embeddings : produces
  document_chunks }o--|| chunk_revisions : "current / published revision"
  documents }o--|| document_versions : "active version"
```

### Ownership constraints

Every tenant table has `org_id`. Child tables reference parents through composite foreign keys
`(id, org_id)`, so a row can never point at another organization's parent even if the
application passes a wrong id.

## Row-level security

The API opens every request transaction with:

```sql
SELECT set_config('app.org_id', :org, true), set_config('app.user_id', :user, true),
       set_config('app.role_ids', :roles, true), set_config('app.clearance', :level, true);
```

Settings are transaction-local, so pooled connections never leak context.

| Table | `rag_app` policy |
|---|---|
| `knowledge_bases` | same organization and `app_kb_access_level(id, visibility) >= 1` (organization-visible, or a user/role grant) |
| `documents` | same organization and `app_document_visible(id, kb_id, classification)`: classification ≤ clearance, KB visible, and the user/role is on the ACL, or the document has no ACL and is not `restricted` |
| `document_versions`, `document_sections`, `chunk_sets`, `document_chunks`, `chunk_revisions`, `chunk_embeddings` | same organization and the parent document is visible (the sub-query is itself filtered by the documents policy) |
| other tenant tables | same organization |
| `memberships` | same organization, or the user's own memberships (to resolve the organization at sign-in) |
| `audit_events` | read and insert within the organization; no update/delete grant |

`rag_worker` policies are `org_id = app_org_id()` on every tenant table. Without context, all
queries return zero rows (tested).

Clearance levels: `public` 0, `internal` 1, `confidential` 2, `restricted` 3. A Platform
Administrator has no implicit clearance.

## Versioning invariants

* `chunk_revisions.content_checksum` = SHA-256 of the exact embedded text (context prefix + content).
* `chunk_embeddings` is unique per `(revision_id, model_id)` and stores the checksum it was computed from.
* Search joins embedding → revision on **both** id and checksum, and serves only
  `document_chunks.published_revision_id`. Editing changes `current_revision_id` only.
* At most one `published` chunk set per document (partial unique index). Publishing marks the
  previous set `superseded` and moves `documents.active_version_id` in the same transaction.
* Deleting a document deletes its vectors immediately and clears every published revision;
  the purge job later removes objects, extracted text and chunk rows.

## Indexes

| Index | Purpose |
|---|---|
| `chunk_embeddings_hnsw_cosine` — HNSW `vector_cosine_ops` (m=16, ef_construction=64) | approximate nearest neighbours; `hnsw.ef_search=100` and `hnsw.iterative_scan=relaxed_order` per query so RLS/filters still return k results |
| `chunk_revisions_tsv` — GIN on generated `search_tsv` | full-text: heading (weight A, English), content (B, English), auxiliary tokens (C, simple) |
| `chunk_revisions_trgm` — GIN trigram on content | exact substring matches for error codes and IPs |
| `chunk_embeddings_reuse` | reuse vectors of identical text (same checksum and model) |
| `chunk_sets_one_published` (partial unique) | one searchable set per document |

## Future embedding models

`chunk_embeddings.embedding` is `vector(1024)`. A model with another dimension needs a new
migration (a new table or column plus its own HNSW index) and a new `embedding_models` row.
Vectors from different models or revisions are never compared: search filters on `model_id`
and the API refuses queries when the embedding service reports a different revision
(`409 model_mismatch`).
