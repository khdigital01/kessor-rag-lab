# Database schema

PostgreSQL 17 with pgvector 0.8.7 and `pg_trgm`. Base schema, roles and row-level security are
described in [../database.md](../database.md); this page maps the brief's logical model to the
actual tables and lists what the enhancement added.

## Logical model → tables

| Brief entity | Table(s) | Notes |
|---|---|---|
| Tenants | `organizations` | every tenant table carries `org_id`; composite foreign keys `(id, org_id)` |
| Users, roles | `users`, `memberships`, `membership_roles`, `roles`, `permissions`, `role_permissions` | local accounts (0004) and OIDC users |
| Collections | `knowledge_bases`, `knowledge_base_permissions` | |
| Documents, document versions | `documents`, `document_versions`, `document_acls`, `document_sections` | SHA-256, MIME, size, classification, owner, source URI, status, error code |
| Document chunks | `chunk_sets`, `document_chunks`, `chunk_revisions` | text, token count, page span, heading path, offsets, checksum; `identifiers text[]` (0005) |
| Chunk embeddings | `embedding_models`, `chunk_embeddings` | `vector(1024)` keyed by revision + checksum + model |
| Ingestion jobs | `ingestion_jobs`, `embedding_jobs`, `processing_events`, `connectors`, `connector_sync_runs` | |
| Search requests | `search_test_runs`, `search_test_results` | recorded Search Lab runs and feedback |
| Retrieval traces, LLM requests | `rag_requests` (0006) | chat and preview: mode, destination, decision, stages, selected chunk IDs, usage; question as SHA-256 + length by default |
| LLM providers | configuration (`LOCAL_LLM_*`, `EXTERNAL_LLM_*`) | not stored in the database; credentials never stored |
| Security policies | code + `security/policies/*` + `system_settings` | policy version recorded on each decision |
| Audit logs | `audit_events` | append-only for runtime roles; `llm.chat` / `llm.preview` events added |
| Evaluation datasets, results | `evaluation_datasets`, `evaluation_queries`, `relevance_judgments`, `evaluation_runs` | |

## Migrations

| Revision | Content | Type |
|---|---|---|
| 0001 | initial schema (`infra/migrations/sql/0001_schema.sql`) | base |
| 0002 | row-level security policies, authorization functions, grants | base |
| 0003 | permissions, roles, role-permission mapping | reference data |
| 0004 | local username/password accounts | additive |
| 0005 | `chunk_revisions.identifiers text[] NOT NULL DEFAULT '{}'`, GIN index `chunk_revisions_identifiers`, backfill from each revision's own content | additive, non-destructive |
| 0006 | `rag_requests` (RLS: org + owner, `rag_app` SELECT/INSERT only, `rag_worker` SELECT/DELETE for retention), permissions `llm.use`, `llm.external` | additive, non-destructive |

No migration in this enhancement drops or rewrites existing data. Both downgrades remove only what
the migration added. `make backfill-identifiers` recomputes the derived `identifiers` column at any
time (idempotent; content, checksums and vectors are untouched).

## Indexes used by retrieval

| Index | Kind | Used by |
|---|---|---|
| `chunk_embeddings_hnsw_cosine` | HNSW `vector_cosine_ops`, m=16, ef_construction=64 | semantic search (`ORDER BY embedding <=> :q`) |
| `chunk_revisions_tsv` | GIN on generated `search_tsv` (heading A + content B, `english`; auxiliary tokens C, `simple`) | keyword search |
| `chunk_revisions_identifiers` | GIN on `identifiers` | exact identifier matching (`&&`, equality per element) |
| `chunk_revisions_trgm` | GIN trigram on content | substring lookups |
| organization / document / chunk-set foreign-key indexes | B-tree | RLS predicates, joins, filters |

```sql
-- semantic: cosine distance, similarity = 1 - distance
SELECT e.chunk_id, 1 - (e.embedding <=> CAST(:qvec AS vector(1024))) AS similarity
FROM chunk_embeddings e ... WHERE e.model_id = :model_id AND <RLS + filters>
ORDER BY e.embedding <=> CAST(:qvec AS vector(1024)) LIMIT :limit;

-- keyword: lexical rank + exact identifiers (not BM25)
SELECT r.id, ts_rank_cd(r.search_tsv, q.query, 32) AS fts_rank,
       ARRAY(SELECT unnest(r.identifiers) INTERSECT SELECT unnest(CAST(:idents AS text[]))) AS matched
FROM q CROSS JOIN chunk_revisions r
WHERE r.search_tsv @@ q.query OR r.identifiers && CAST(:idents AS text[]);
```

All values are bound parameters (`:qvec`, `:idents`, filters); SQL text is only assembled from
constant fragments.

## Filtered HNSW

Row-level security and filters are applied in the same query as the HNSW scan. Queries set
`hnsw.ef_search` (≥ limit) and `hnsw.iterative_scan = relaxed_order` so a selective filter keeps
scanning instead of returning fewer than k rows. At the current data size (68 vectors) PostgreSQL
prefers an exact scan; the benchmark forces the HNSW plan and compares it with exact search (see
[../evaluation/RETRIEVAL_BENCHMARKS.md](../evaluation/RETRIEVAL_BENCHMARKS.md)).

## Khmer and full-text search

PostgreSQL's `english` and `simple` configurations do not segment Khmer (no spaces between words).
KESSOR RAG Lab adds hashed Khmer grapheme-cluster bigrams as auxiliary tokens so Khmer substrings can match
lexically. This is a recall aid, not word segmentation: it can match across word boundaries and
does not understand inflection or synonyms. Semantic search (BGE-M3) is the primary Khmer retriever.

## Storage estimates

| Quantity | Formula | BGE-M3 |
|---|---|---|
| Raw Float32 vector | dimensions × 4 bytes | 4 096 bytes |
| pgvector logical value | 4 × dimensions + 8 bytes | 4 104 bytes |
| Actual table + TOAST + index | measured with `pg_total_relation_size`, `pg_relation_size` | see the benchmark report |

The estimates exclude row headers, TOAST, alignment, HNSW graph links and dead tuples; actual sizes
are reported separately by `/api/v1/stats` (administrators) and the benchmark.
