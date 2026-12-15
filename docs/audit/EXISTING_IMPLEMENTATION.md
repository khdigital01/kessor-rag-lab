# Phase 0: existing implementation audit

> **Renamed on 2026-12-15:** AskBase is now **KESSOR RAG Lab**. This page records work done under the
> old name and keeps it. Internal identifiers that still use `askbase` are listed in
> [../BRANDING.md](../BRANDING.md).

> This page is the **baseline** record: statuses describe the code before any change. The state
> after the enhancement, the deviations from the plan below, and the final implementation matrix
> are in [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md).

Audit date: 2026-12-13. Repository state: commit `e94b00c` on `main`, working tree clean before the audit.
Product name in the code: **AskBase**. The brief calls the project "RAG Practical Lab Kit". This audit
treats them as the same project and does not rename anything.

Method: every status below comes from reading the executable code (file and function given) and from
running the existing test suites on the running Docker stack (see [Test evidence](#test-evidence)).
Documentation and function names alone were not accepted as evidence.

Statuses: `IMPLEMENTED`, `PARTIALLY_IMPLEMENTED`, `MISSING`, `FAILED`, `NOT_TESTED`, `FUTURE_PHASE`.

## Actual technology stack

| Layer | Technology (pinned in the repo) |
|---|---|
| Containers | Docker Compose v2: `compose.yml` + `compose.dev.yml` / `compose.prod.yml`, optional `compose.monitoring.yml` |
| API | Python 3.12, FastAPI, SQLAlchemy 2 + psycopg 3, Alembic, Pydantic settings |
| Worker | Celery + Redis 7.4 |
| Database | PostgreSQL 17 with pgvector 0.8 (`pgvector/pgvector:0.8.7-pg17-bookworm`), `pg_trgm` |
| Embeddings | `BAAI/bge-m3`, revision `5617a9f61b028005a4858fdac845db406aefb181`, sentence-transformers on CPU, own FastAPI service |
| Tokenizer | Hugging Face `tokenizers` reading the model's `tokenizer.json` (Unigram, 250 002 entries) |
| Chunking | Own engine + LangChain `RecursiveCharacterTextSplitter` with a BGE-M3 token length function |
| Parsing | pdfplumber, Tesseract OCR (eng + khm), python-docx, openpyxl, BeautifulSoup |
| Storage | SeaweedFS S3 (development), any S3 API in production |
| Malware scan | ClamAV 1.4 (INSTREAM) |
| Identity | Local username/password accounts (default); Keycloak 26 OIDC behind `AUTH_SSO_ENABLED` |
| Frontend | Next.js 16 App Router, React 19, Tailwind 4, TanStack Query, English and Khmer UI |
| Tests | pytest (unit, integration, security, evaluation), vitest, Playwright |

## Component audit

### Docker: complete local deployment — `IMPLEMENTED`

- **Implementation:** `compose.yml` defines 11 long-running services and one-shot init services (`rag-migrate`, `rag-model-init`, `rag-storage-init`, `rag-certs-init`). `Makefile` targets `init`, `up`, `health`, `test-*`, `backup`, `restore`.
- **Tests:** `make health` (10 checks); `tests/integration/test_services.py`.
- **Problems:** `rag-api` is attached to `application_network`, which has internet egress. Nothing in the API needs egress today (connectors run in the worker).
- **Security risks:** with a future external LLM provider, any API code path could reach the internet, not just a gateway.
- **Recommended:** keep the LLM gateway as the only code path to external providers now; in Phase 3 move it to its own container and remove egress from `rag-api`.
- **Migration impact:** none.

### PDF extraction — `PARTIALLY_IMPLEMENTED`

- **Implementation:** `packages/parsers/pdf_parser.py` `PdfParser.parse` extracts per-page lines with page numbers, detects headings by font size, runs Tesseract OCR per page when the text layer is missing or garbled (`OCR_ENABLED`, `MAX_OCR_PAGES`, `OCR_LANGUAGES=eng+khm`). Parsing runs in a sandboxed subprocess with memory and time limits (`packages/parsers/sandbox.py`).
- **Tests:** `test_pdf_pages_and_headings`, `test_ocr_scanned_pdf` (unit).
- **Problems:**
  1. An image-only PDF processed with OCR disabled (or past the OCR page limit) produces zero text, gets a warning event, and still finishes as `review_required` with zero chunks. That is an empty document reported as a successful one.
  2. No removal of repeated page headers and footers. They end up inside chunks and can dominate keyword ranking.
- **Recommended:** fail such documents with error code `ocr_required`; add configurable repeated header/footer removal.
- **Migration impact:** none (uses the existing `failed` status and `error_code` column).

### Document processing: cleaning and normalization — `IMPLEMENTED`

- **Implementation:** `packages/shared/text.py` `normalize_text` (NFC, control characters, whitespace, paragraph breaks; Khmer combining marks and zero-width separators kept), `detect_language`, sensitive-data flags (`packages/security/sensitive.py`). Parsers for DOCX, XLSX, CSV, HTML, JSON tickets, TXT and Markdown keep headings, lists and tables. Duplicate uploads are detected by SHA-256 per knowledge base (`apps/api/app/routers/documents.py`, `_store_upload`).
- **Tests:** `tests/unit/test_text_khmer.py`, `tests/unit/test_parsers.py`.
- **Problems:** header/footer removal missing (see PDF).
- **Migration impact:** none.

### Tokenizer: BGE-M3 tokenizer — `IMPLEMENTED`

- **Implementation:** `packages/shared/tokenizer.py` `TokenCounter` loads `tokenizer.json` from `/models/tokenizers/bge-m3` (written by `scripts/models/prepare_model.py` from the pinned revision; checksums in `scripts/models/bge-m3.manifest.json`). It runs locally and offline.
- **Tests:** `test_token_count_is_not_character_count`.
- **Problems:** no Tokenizer Inspector. Token IDs, pieces and Unigram scores are not exposed anywhere for learning.
- **Recommended:** add `POST /api/v1/lab/tokenize` and a Learning Lab page that reads IDs and scores from the real `tokenizer.json`.
- **Migration impact:** none.

### Token counting: actual token count — `IMPLEMENTED`

- **Implementation:** `TokenCounter.count` (content tokens, no special tokens) is used for chunk sizes, overlap, document token totals and context budgets; the embedding service counts with special tokens (`apps/embedding/app/model.py` `count_tokens`) and rejects inputs over 8 192 tokens instead of truncating.
- **Tests:** `test_token_count_is_not_character_count`, `test_batch_and_token_limits`, `test_embedding_service_rejects_over_limit`.
- **Problems:** none found.

### Chunking: configurable token-based chunking — `IMPLEMENTED`

- **Implementation:** `packages/chunking/config.py` `ChunkingConfig` (default heading-aware recursive, 500 tokens, 80 overlap, validation that overlap < size and size fits the model limit minus a 128-token prefix budget); 9 strategies in `packages/chunking/strategies.py`; pipeline in `packages/chunking/engine.py` `run_chunking`. Chunks keep heading path, page, character offsets, token count and content checksum (`packages/shared/chunk_store.py`). Chunking Studio previews without writing.
- **Tests:** 15 tests in `tests/unit/test_chunking.py`; `test_preview_does_not_write` (integration).
- **Problems:** the Studio statistics do not show total chunk tokens including overlap or estimated vector storage per configuration.
- **Recommended:** add those two statistics.
- **Migration impact:** none.

### Embeddings: local BGE-M3 — `IMPLEMENTED`

- **Implementation:** `apps/embedding/app/main.py` (`/health`, `/ready`, `/v1/models`, `/v1/embeddings`, `/v1/tokenize`, `/metrics`), `model.py` (offline load, weight checksum verification, 1 024-dimension check, L2 normalization, batch size, concurrency limit, timeouts). Embedding jobs with progress and retries in `apps/worker/app/tasks/embed.py`. Query/index model mismatch returns HTTP 409 (`apps/api/app/routers/search.py` `run_search`). The embedding container has no network egress (`ai_network` is internal).
- **Tests:** `apps/embedding/tests/test_api.py` (5), `test_embedding_service_real_model`, `scripts/security/check_offline_embedding.py`.
- **Problems:** no Embedding Inspector (norm, first values, storage estimate). GPU is not supported (CPU-only image).
- **Recommended:** add `POST /api/v1/lab/embed` and a Learning Lab tab. GPU stays future work.
- **Migration impact:** none.

### Database: PostgreSQL — `IMPLEMENTED`

- **Implementation:** `infra/migrations/sql/0001_schema.sql` (organizations = tenants, users, roles, knowledge bases = collections, documents, document versions, sections, chunk sets, chunks, revisions, embeddings, ingestion/embedding jobs, evaluation tables, search runs, audit events), Alembic versions 0001–0004.
- **Tests:** `test_migrations_applied_schema_present`, `test_runtime_roles_cannot_bypass_rls`.
- **Problems:** no tables for LLM requests or request traces (Phase 2).

### Vector extension: pgvector — `IMPLEMENTED`

- `chunk_embeddings.embedding vector(1024)`; `test_postgres_and_pgvector`.

### Vector index: HNSW — `IMPLEMENTED`

- **Implementation:** `chunk_embeddings_hnsw_cosine` (`m = 16, ef_construction = 64`, `vector_cosine_ops`). Queries set `hnsw.ef_search` and `hnsw.iterative_scan = relaxed_order` so filtered searches keep scanning (`packages/retrieval/search.py` `vector_search`).
- **Problems:** filtered-HNSW recall has never been measured against an exact scan.
- **Recommended:** add an HNSW-versus-exact recall check to the benchmark.

### Semantic search: cosine similarity — `IMPLEMENTED`

- **Implementation:** `vector_search` orders by `<=>` (cosine distance) and reports `1 - distance` as `vector_similarity`; default 30 candidates; filters and row-level security apply inside the SQL.
- **Problems:**
  1. The mode is called `vector`; the brief's name `semantic` is not accepted.
  2. Defaults (`SEARCH_VECTOR_CANDIDATES`, `SEARCH_KEYWORD_CANDIDATES`, `SEARCH_FINAL_K`, `SEARCH_RRF_K`) exist in `packages/shared/config.py` but the request schema hard-codes the same numbers, so changing the environment has no effect.
  3. Equal distances have no tie-breaker.
- **Migration impact:** none.

### Keyword search: PostgreSQL FTS — `PARTIALLY_IMPLEMENTED`

- **Implementation:** generated `chunk_revisions.search_tsv` (English config for heading and content, `simple` config for `keyword_aux`) with a GIN index; `keyword_search` uses `ts_rank_cd` (normalization 32) plus a 0.25 boost per technical token found with `ILIKE`; Khmer text is indexed as hashed grapheme-cluster bigrams (`packages/shared/text.py` `khmer_keyword_tokens`).
- **Tests:** `test_technical_tokens_and_keyword_aux`, `test_khmer_keyword_tokens_are_ascii_and_stable`; retrieval evaluation.
- **Problems:**
  1. Exact identifiers cover only IPv4/CIDR, constant-style codes (`ERR_X`, `ABC-123`, `E1234`, `0x…`) and `port N`. CVE IDs happen to match the generic pattern; file hashes, software versions, package names (`name@1.2.3`, purl), domains, IPv6, GHSA and CWE IDs do not.
  2. The `ILIKE '%token%'` boost is a substring match: `10.0.0.1` also matches `10.0.0.10`.
  3. The score is labelled only "keyword"; it is `ts_rank_cd` plus boosts, not BM25, and the API does not say so.
  4. Ties on score are broken by `chunk_index` only, which is not unique across documents.
- **Recommended:** a `chunk_identifiers` table (kind, normalized value, B-tree index, row-level security like other chunk data) filled at chunk-revision time and backfilled once; exact identifier matches added to keyword retrieval; the score components returned separately and labelled.
- **Migration impact:** additive migration (new table, backfill of a derived column). No existing data is removed.

### Hybrid search: Reciprocal Rank Fusion — `IMPLEMENTED`

- **Implementation:** `run_search` executes both `vector_search` and `keyword_search` for `hybrid` (it is not semantic search renamed); `packages/retrieval/rrf.py` `reciprocal_rank_fusion` computes `sum w / (k + rank)` with 1-based ranks; a missing rank contributes nothing; results are deduplicated by chunk ID (`hybrid_merge`); `rrf_k`, candidate counts and `top_k` are per-request parameters; row-level security filters tenant, knowledge base, classification and document ACLs before ranking.
- **Tests:** `test_rrf_rewards_agreement`, `test_rrf_weights`, `test_approve_embed_publish_and_search`, `test_compare_and_context_preview`, evaluation.
- **Problems:** ties keep first-seen order rather than a stable key; the per-result RRF contributions are not returned, so the UI cannot explain why a chunk was chosen; the final rank is returned as `rank` only.
- **Recommended:** deterministic tie-break (score, best individual rank, chunk ID), return each list's rank and contribution.

### Context builder — `PARTIALLY_IMPLEMENTED`

- **Implementation:** `packages/retrieval/context.py` `build_context_package` builds a preview prompt with numbered sources under a BGE-M3 token budget (`POST /api/v1/search/context-preview`). Nothing is sent anywhere.
- **Problems:** counts tokens with the BGE-M3 tokenizer (not the destination model's), no duplicate/overlap removal, no evidence-sufficiency check, no record of excluded chunks, single concatenated prompt string instead of message roles, no classification or redaction.
- **Recommended:** a provider-independent Context Builder and Prompt Builder in a new `packages/llm` package; keep the existing preview endpoint working.

### LLM integration: local and optional external — `MISSING`

- No provider code, no chat endpoint. Phase 1 deliberately had no LLM.
- **Recommended:** provider interface with `retrieval_only` (default), `local_llm` (OpenAI-compatible endpoint such as Ollama or llama.cpp) and `external_llm` (OpenAI API, disabled by default), plus a mock provider for tests.

### Security gateway: data protection and routing — `MISSING`

- Building blocks exist: document classifications (`public`, `internal`, `confidential`, `restricted`), user clearance, sensitive-data detection (`packages/security/sensitive.py`).
- **Recommended:** a mandatory gateway that classifies the whole outbound request, applies the policy matrix, redacts, never falls back from local to external, and records decisions.

### RBAC: document-level permissions — `IMPLEMENTED`

- **Implementation:** roles and permissions (`packages/shared/constants.py`), API permission checks (`apps/api/app/deps.py` `require`), knowledge-base permissions, document ACLs and classification clearance enforced by PostgreSQL row-level security (`infra/migrations/sql/0002_security.sql`, functions `app_kb_access_level`, `app_document_visible`). Chunks, revisions and vectors inherit document visibility.
- **Tests:** `test_rbac_read_only_user`, `test_platform_admin_without_clearance_cannot_read_confidential`, `test_document_acl_and_immediate_revocation`, `test_chunk_ids_of_hidden_documents_are_not_retrievable`.

### Tenant isolation — `IMPLEMENTED`

- **Implementation:** every tenant table has `org_id` and an RLS policy on transaction-local `app.org_id`; runtime roles `rag_app` and `rag_worker` cannot bypass RLS.
- **Tests:** `test_cross_organization_isolation`, `test_database_rls_without_context_returns_nothing`, `test_database_rls_blocks_other_org_even_with_max_clearance`, `test_runtime_roles_cannot_bypass_rls`.
- **Problems:** isolation of future chat, prompt preview and trace endpoints must be tested when they are added.

### Evaluation: retrieval quality metrics — `IMPLEMENTED`

- **Implementation:** `packages/retrieval/evaluation.py` (Precision@k, Recall@k, MRR, nDCG@k with chunk, section and document judgments), `apps/api/app/routers/evaluations.py`, Evaluation page.
- **Tests:** `tests/unit/test_retrieval_math.py`, `tests/evaluation/test_retrieval_evaluation.py`.
- **Problems:** no cybersecurity queries (CVE, SBOM, hashes, versions), no synonym or cross-language queries in the dataset, no latency percentiles or CPU/RAM figures, no HNSW-versus-exact check.

### SBOM: dependency inventory — `MISSING`

- Python dependencies are pinned (`packages/constraints.txt`, `apps/embedding/constraints.txt`), images are pinned by version, the model has a checksum manifest. There is no SBOM, vulnerability scan, secret scan, CI pipeline or model inventory document.
- **Recommended:** `make sbom`, `make scan`, `make secrets-scan` using pinned Syft, Trivy and Gitleaks containers; a model inventory; a CI release-gate definition.

### UI: practical learning and visualization — `PARTIALLY_IMPLEMENTED`

- **Implementation:** Dashboard, Knowledge Bases, Documents, Upload, Chunking Studio, Embedding Jobs, Search Lab (vector/keyword/hybrid, comparison, chunking variants, context preview, relevance feedback), Evaluation, Connectors, Admin, English and Khmer.
- **Tests:** `apps/web/tests` (vitest), `tests/e2e/specs/acceptance.spec.ts` (Playwright).
- **Problems:** no tokenizer, embedding or RRF learning views; the Search Lab says "Vector" where the brief says "Semantic"; there is no explanation of why a chunk was ranked; no chat playground or LLM prompt preview; no security dashboard for LLM policy.

## Summary

| Component | Status |
|---|---|
| Docker | IMPLEMENTED |
| PDF extraction | PARTIALLY_IMPLEMENTED (empty scanned PDFs, headers/footers) |
| Document processing | IMPLEMENTED |
| Tokenizer | IMPLEMENTED (no inspector) |
| Token counting | IMPLEMENTED |
| Chunking | IMPLEMENTED |
| Embeddings | IMPLEMENTED (CPU only) |
| Database | IMPLEMENTED |
| Vector extension | IMPLEMENTED |
| Vector index | IMPLEMENTED (filtered recall not measured) |
| Semantic search | IMPLEMENTED (naming, env defaults, ties) |
| Keyword search | PARTIALLY_IMPLEMENTED (identifier coverage, substring matching) |
| Hybrid search | IMPLEMENTED (no explanation, tie-break) |
| Context builder | PARTIALLY_IMPLEMENTED (preview only) |
| LLM integration | MISSING (Phase 2 by design) |
| Security gateway | MISSING |
| RBAC | IMPLEMENTED |
| Tenant isolation | IMPLEMENTED |
| Evaluation | IMPLEMENTED (dataset gaps) |
| SBOM | MISSING |
| UI | PARTIALLY_IMPLEMENTED |

## Test evidence

Baseline run on the existing code before any change (results recorded in
[the implementation report](IMPLEMENTATION_REPORT.md#baseline)).

## Implementation plan

Everything below reuses the existing services, schema and UI. No existing table, column, endpoint,
volume or document is removed. Database changes are additive.

| Step | Work | Reuses | Adds |
|---|---|---|---|
| 1A | Fail image-only PDFs with `ocr_required`; repeated header/footer removal (`PDF_STRIP_REPEATED_LINES`); Tokenizer Inspector API | parsers, `TokenCounter`, `tokenizer.json` | `apps/api/app/routers/lab.py` |
| 1B | Embedding Inspector API (dimensions, norm, values, timing, storage estimates); actual database and index sizes for administrators | embedding service, `/api/v1/stats` | lab endpoint |
| 1C | `semantic` mode name (old `vector` kept), environment-driven defaults (`SEMANTIC_TOP_K`, `KEYWORD_TOP_K`, `HYBRID_TOP_K`, `RRF_K`), deterministic ties, per-result RRF contributions, labelled keyword score components, exact identifiers for CVE/GHSA/CWE IDs, IPv4/IPv6/CIDR, domains, hashes, versions, packages and error codes | `search.py`, `rrf.py`, `text.py`, `chunk_store.py` | migration 0005 `chunk_identifiers` (+ backfill) |
| 1D | Learning Lab page (tokenizer, embedding and cosine similarity, RRF calculator); Search Lab explanations; synthetic MySQL, CVE and SBOM fixtures; benchmark of keyword, semantic and hybrid retrieval with latency, CPU/RAM and storage; HNSW-versus-exact check | Search Lab, evaluation module, fixture generator | `docs/evaluation/*` |
| 2A | Context Builder and Prompt Builder (message roles, destination-model token budget, duplicate removal, evidence check, selected/excluded IDs) | `retrieval/context.py` stays for the existing preview | `packages/llm` |
| 2B | Security Gateway (classification of the whole request, policy matrix, redaction, deny by default, no fallback, prompt-injection handling) and Prompt Preview endpoint | classifications, `security/sensitive.py` | `packages/llm/gateway.py`, migration for `llm_requests` |
| 2C–2D | Provider interface: mock (tests), OpenAI-compatible local endpoint, OpenAI external; all off by default (`LLM_ENABLED=false`, `LLM_MODE=retrieval_only`, `ALLOW_EXTERNAL_LLM=false`) | `httpx` | providers |
| 2E | `/api/v1/chat` with citation validation and request traces; Chat Playground | search pipeline | trace endpoint |
| 3 | SBOM (CycloneDX, SPDX), vulnerability scan, secret scan, model inventory, CI release-gate definition, threat model, policies | pinned constraints, model manifest | `security/` |
| 4 | Cybersecurity extension interfaces and roadmap (documentation only) | connectors | `docs/` |

Stop conditions: any change that would drop or rewrite user data, change an existing endpoint's
response incompatibly, or enable external inference requires the user's approval first.
