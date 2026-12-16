# Implementation report

> **Renamed on 2026-12-15:** AskBase is now **KESSOR RAG Lab**. This page records work done under the
> old name and keeps it. Internal identifiers that still use `askbase` are listed in
> [../BRANDING.md](../BRANDING.md).

Date: 2026-12-13. Scope: the "RAG Practical Lab Kit — Full Architecture Audit, Enhancement and LLM
Integration" brief, applied to the existing AskBase repository (commit `e94b00c`). Nothing was
renamed, no data, volume or uploaded document was deleted, every migration is additive, and no
external LLM was enabled or called. All changes are uncommitted in the working tree.

## Baseline

Measured on the unchanged code before any modification (same host):

| Suite | Result |
|---|---|
| health | 10/10 PASS |
| Python unit / embedding unit / web unit | 78 / 5 / 18 passed |
| integration | 16 passed |
| security | 46 passed, 2 skipped (SSO flow, SSO off) |
| evaluation | 2 passed |
| Playwright e2e | 1 passed |

Retrieval, 19-query v1 dataset, k = 10:

| method | P@10 | R@10 | MRR | nDCG@10 | mean latency |
|---|---|---|---|---|---|
| vector | 0.1842 | 1.0 | 1.0 | 0.9501 | 225.4 ms |
| keyword | 0.1737 | 0.9737 | 0.9474 | 0.9278 | 30.2 ms |
| hybrid | 0.1842 | 1.0 | 0.9737 | 0.9464 | 249.5 ms |

The later runs are slower because the Docker VM ran short of memory, not because of the code
changes. The evidence is in
[RETRIEVAL_BENCHMARKS.md](../evaluation/RETRIEVAL_BENCHMARKS.md#latency).

The baseline audit with per-component findings is [EXISTING_IMPLEMENTATION.md](EXISTING_IMPLEMENTATION.md).

## Answer to the first request: is Hybrid Search fully implemented?

**Yes, and it was before this work**: `hybrid` executes both `vector_search` and `keyword_search`,
fuses them with RRF (`Σ 1/(k+rank)`, 1-based, k = 60, missing rank contributes 0), deduplicates by
chunk ID and applies tenant isolation and document permissions inside the retrieval SQL through
PostgreSQL row-level security. What was missing or needed improvement, and is now done:

| Item | Before | After |
|---|---|---|
| Mode name `semantic` | only `vector` | `/search/semantic` (old `/search/vector` kept) |
| Configurable defaults | env settings ignored by the request schema | `SEMANTIC_TOP_K=30`, `KEYWORD_TOP_K=30`, `HYBRID_TOP_K=20`, `RRF_K=60` from `.env`, overridable per request; `GET /search/config` |
| Exact matching (CVE, IP, hashes, versions, error codes) | partial; `ILIKE` substring (10.0.0.1 matched 10.0.0.10) | `identifiers` column + GIN, equality matching, 16 identifier kinds (CVE, GHSA, CWE, purl, package, MD5/SHA-1/SHA-256/SHA-512, IPv4/CIDR, IPv6, domain, version, error code, code, port), +1.0 score per exact match |
| Keyword score label | "keyword" | `ts_rank_cd + exact-identifier boost (not BM25)` |
| Deterministic ties | first-seen order | score → best individual rank → chunk ID |
| Explanations | rank only | semantic similarity, keyword score, each rank, RRF contributions, final rank, "why selected" |
| Candidate/final counts in UI | fixed | loaded from configuration |
| Evaluation | no CVE/SBOM/synonym/cross-language queries, no latency percentiles, no CPU/RAM | 24-query hybrid benchmark + v1, Recall/Precision@K, MRR, nDCG, p50/p95, CPU/RAM, storage, HNSW vs exact |

## Final implementation matrix

Status legend: **Tested** = implemented and tested · **Not tested** = implemented but not tested ·
**Partial** = partially implemented · **Blocked** · **Future**.

| Feature | Before | After | Test evidence | Status |
|---|---|---|---|---|
| Docker deployment | complete | + `llm`/`llm-pull` profiles, `release-build`, web runtime without npm | health 10/10, all suites | Tested |
| PDF text + page metadata | yes | unchanged | `test_pdf_pages_and_headings`, Lab 01 | Tested |
| Scanned PDF handling | empty doc reported as success | fails with `ocr_required` (or OCR) | `test_image_only_pdf_without_ocr_is_rejected_not_empty_success` | Tested |
| Header/footer removal | missing | `PDF_STRIP_REPEATED_LINES` | unit (2), seeded PDF chunks checked | Tested |
| DOCX, TXT, MD, HTML, JSON, CSV | yes | unchanged | `test_parsers.py` | Tested |
| Document metadata, SHA-256, duplicates | yes | unchanged | existing tests | Tested |
| BGE-M3 tokenizer, pinned, local | yes | unchanged | unit | Tested |
| Tokenizer Inspector | missing | `POST /lab/tokenize` + Learning Lab | unit (2), e2e | Tested |
| Token counting | yes | unchanged | unit | Tested |
| Token-based chunking (fixed, recursive, heading, paragraph, overlap) | yes | + overlap token excess, vector storage estimates per configuration | `test_chunking.py` (15) | Tested |
| Page-aware chunking | page spans on chunks | unchanged (no one-chunk-per-page strategy) | unit | Partial |
| Local BGE-M3 embeddings (CPU), revision check | yes | unchanged | embedding unit (5), integration | Tested |
| GPU acceleration | no | no | — | Future |
| Embedding Inspector | missing | `POST /lab/embed` + Learning Lab | e2e, measured values in Lab 05 | Tested |
| PostgreSQL + pgvector `vector(1024)` + HNSW cosine | yes | unchanged | `test_postgres_and_pgvector`, `test_migrations_applied_schema_present` | Tested |
| Filtered HNSW recall vs exact | not measured | measured (forced HNSW plan) | benchmark | Tested |
| PostgreSQL FTS (tsvector + GIN) | yes | score labelled, not BM25 | integration, benchmark | Tested |
| Exact identifiers | partial | migration 0005, `shared/identifiers.py` | unit (7), `test_worker_writes_exact_identifiers`, benchmark | Tested |
| Khmer lexical search | grapheme bigrams | evaluated, limitations documented | benchmark by language | Partial (limitation of PostgreSQL FTS) |
| Semantic search (cosine similarity = 1 − distance) | yes (named vector) | `semantic` mode, env defaults, ties | integration, e2e, benchmark | Tested |
| Hybrid RRF, dedupe, permissions in SQL | yes | explanations, config, deterministic ties | unit (2), e2e, benchmark | Tested |
| Optional reranking | missing | stage shown as skipped | — | Future |
| BGE-M3 sparse / multi-vector | missing | documented as separate capability | — | Future |
| Search Playground (modes, comparison, why-selected) | partial | Search Lab updated | e2e | Tested |
| Retrieval trace, Prompt Preview tabs | missing | Ask page | e2e | Tested |
| Context Builder | preview string | `packages/llm/context_builder.py` | unit (`test_duplicates_budget_and_evidence`, …) | Tested |
| Prompt Builder (message roles, untrusted sources) | missing | `packages/llm/prompt_builder.py` | unit, mock e2e | Tested |
| Security Gateway (classification, policy, redaction, injection) | missing | `packages/llm/gateway.py` | unit (18 + 4), live (7) | Tested |
| Prompt Preview (never transmitted) | missing | `POST /llm/preview` | live + mock e2e + browser | Tested |
| `retrieval_only` mode (default) | — | `/chat` | live, e2e | Tested |
| `local_llm` via OpenAI-compatible endpoint | — | provider + Ollama profile | mock provider and mocked HTTP transport only | Not tested (no real model run) |
| `external_llm` | — | provider, off by default, public-only | mock provider only (by design no external call) | Not tested (real provider) |
| Streaming answers | — | `/chat/stream` (SSE) | `test_streaming_checks_policy_first_and_validates_citations` (mock) | Tested (mock) |
| Citation validation | — | invalid IDs reported, never resolved | unit + integration | Tested |
| Request lifecycle trace | — | `rag_requests` + `/requests/{id}/trace` | live tests | Tested |
| RBAC, document permissions | yes | + `llm.use`, `llm.external` | access-control tests | Tested |
| Tenant isolation | yes | + chat, preview, trace | `test_tenant_isolation_of_chat_and_preview` | Tested |
| Dashboard: tokens, actual DB size, vector storage, LLM usage, security events | partial | `/stats` extended, two dashboard cards | API checked as admin and read-only; e2e screenshot | Not tested (no automated assertion) |
| Learning Lab (tokenizer, embedding, RRF) | missing | new page | e2e | Tested |
| Security dashboard (policies, blocked requests, redactions, model inventory) | partial | LLM gateway section | API checked (admin 200, manager 403) | Not tested (no automated assertion) |
| Retrieval evaluation (Recall, Precision, MRR, nDCG, latency, CPU, RAM, storage) | partial | `make benchmark` | executed, see benchmarks | Tested |
| SBOM CycloneDX + SPDX | missing | `make sbom` (Syft) | executed on source + 4 release images | Tested |
| SBOM page in the app (2026-12-16) | missing | `/admin/sbom`: gate, scans, SBOM downloads, vulnerabilities, model inventory | e2e `SBOM page lists the SBOMs…` (admin.dev, CycloneDX download); API 200 admin, 403 support.dev; unknown name 404 | Tested |
| Vulnerability scan | missing | `make vuln-scan` (Grype) | executed | Tested |
| Secret scan | missing | `make secrets-scan` (Gitleaks) | executed + positive control | Tested |
| Static analysis | missing | `make sast` (Semgrep) | executed, 3 ERRORs reviewed as false positives | Tested |
| Model inventory | checksum manifest | `security/model-inventory.json` | executed | Tested |
| CI release gate | missing | `.github/workflows/release-gate.yml` + `make release-gate` | targets run locally; workflow never run | Not tested |
| Artifact signing (Cosign) | missing | not implemented | — | Future |
| Vulnerability exceptions with expiry | missing | `security/policies/vulnerability-exceptions.json` | used by the gate | Tested |
| Retention of request traces | — | nightly job | task executed | Tested |
| Network egress restricted to the gateway | api had egress | local LLM/embeddings internal; external egress via host firewall | `check_offline_embedding.py` | Partial |
| Public license | none | none (owner decision) | — | Blocked |
| Cybersecurity extensions | — | interfaces + roadmap documented | — | Future |

## Database migration summary

| Migration | Change | Destructive? |
|---|---|---|
| 0005_exact_identifiers | `chunk_revisions.identifiers text[] NOT NULL DEFAULT '{}'`, GIN index, backfill from content | No (additive, derived) |
| 0006_llm_gateway | `rag_requests` table with RLS (org), grants (`rag_app` SELECT/INSERT, `rag_worker` SELECT/DELETE), permissions `llm.use`, `llm.external` | No (additive) |

Also: `make backfill-identifiers` (idempotent repair of the derived column; used once, 15 rows).

## Reused components

Docker services and networks, PostgreSQL schema and RLS, `TokenCounter`, chunking engine and
strategies, embedding service, `vector_search`/`keyword_search`/`reciprocal_rank_fusion`, evaluation
module and datasets, Search Lab, Chunking Studio, i18n, auth and RBAC, audit log, fixture
generator pattern, Make targets. No framework was replaced.

## Modified files

`.env.example`, `.gitignore`, `Makefile`, `README.md`, `compose.yml`, `compose.prod.yml`,
`apps/web/Dockerfile`, `apps/api/app/main.py`, `apps/api/app/routers/{admin,search,system}.py`,
`apps/worker/app/tasks/{ingest,maintenance}.py`, `packages/chunking/engine.py`,
`packages/parsers/{base,pdf_parser,postprocess}.py`, `packages/retrieval/{rrf,search}.py`,
`packages/shared/{chunk_store,config,constants,models,tokenizer}.py`, `scripts/init/seed_dev.py`,
`apps/web/src/{lib/i18n.tsx,lib/types.ts,components/shell.tsx,components/search/result-card.tsx,components/studio/visuals.tsx}`,
`apps/web/src/app/(app)/{admin/security,chunking-studio,dashboard,search-lab}/page.tsx`,
`docs/{api,architecture,security}.md`, `tests/integration/test_pipeline.py`, regenerated e2e
screenshots and evaluation results.

## New files

* Backend: `apps/api/app/routers/{lab,llm}.py`, `packages/llm/*` (gateway, context builder, prompt
  builder, pipeline, registry, types, providers: base, mock, openai_compatible),
  `packages/shared/identifiers.py`, migrations `0005`, `0006`.
* Frontend: `apps/web/src/app/(app)/{ask,learning-lab}/page.tsx`.
* Scripts: `scripts/benchmarks/retrieval_benchmark.py`, `scripts/fixtures/generate_lab_fixtures.py`,
  `scripts/maintenance/backfill_identifiers.py`, `scripts/security/{model_inventory,summarize_scans}.py`.
* Security: `.gitleaks.toml`, `.github/workflows/release-gate.yml`, `security/` (README, policies,
  threat-model pointer, model inventory, SBOM readme, scan summary).
* Tests: `tests/unit/test_{identifiers_and_rrf,extraction_and_tokenizer_lab,llm_gateway}.py`,
  `tests/integration/test_llm_mock_e2e.py`, `tests/security/test_llm_gateway_live.py`,
  `tests/e2e/specs/learning-and-ask.spec.ts`; fixtures `mysql-troubleshooting.pdf`,
  `mysql-guide-khmer.md`, `security-advisories.md`, `sbom-webshop.cdx.json`, `prompt-injection-sample.md`.
* Docs: `docs/architecture/*` (5), `docs/labs/*` (14), `docs/security/*` (4), `docs/evaluation/*` (2),
  `docs/audit/*` (2), `docs/roadmap/CYBERSECURITY_ROADMAP.md`.

## Deviations from the Phase 0 plan

| Plan | Done instead | Reason |
|---|---|---|
| `chunk_identifiers` table | `identifiers text[]` column on `chunk_revisions` + GIN | inherits the revision's RLS and lifecycle (edit → new revision → new identifiers) with no extra joins |
| Trivy | Grype | scans the Syft SBOMs directly (one inventory for SBOM and scan); the brief allows either |
| `llm_requests` table | `rag_requests` | also records retrieval-only and preview requests |
| Gateway in its own container | gateway module inside `rag-api` | kept the deployment small; external egress control relies on the host firewall (roadmap item) |

## Retrieval benchmark (summary)

This is the measured run of `make benchmark` on 2026-12-13, made after the identifier fix. The
full tables are in [../evaluation/RETRIEVAL_BENCHMARKS.md](../evaluation/RETRIEVAL_BENCHMARKS.md).
The setup was:

* synthetic data: 15 documents, 72 chunks;
* Intel i9-9880H, CPU only;
* host load average about 8–10, with 30 other containers on the same Docker VM.

Hybrid search benchmark v1 (24 queries), k = 10:

| method | Recall@10 | MRR | nDCG@10 | latency mean ms |
|---|---|---|---|---|
| keyword | 0.9375 | 0.9375 | 0.9043 | 100.5 |
| semantic | 1.0 | 0.941 | 0.9161 | 843.7 |
| hybrid | 1.0 | 1.0 | 0.9644 | 889.7 |

Synthetic retrieval set v1 (19 queries), k = 10:

| method | MRR | nDCG@10 |
|---|---|---|
| keyword | 0.9211 | 0.9118 |
| semantic | 1.0 | 0.9501 |
| hybrid | 0.9737 | 0.9407 |

Keyword MRR on set v1 fell from 0.9474 at baseline to 0.9211. The cause is the four new synthetic
lab documents, not the search code: the new Khmer MySQL guide shares the phrase "មិនដំណើរការ"
("not working") with the query `DNS មិនដំណើរការ` and now outranks the DNS section in keyword
search. Semantic and hybrid search are unchanged on this set.

**Exact identifiers.** The IP query `10.40.8.15` has MRR 0.25 in semantic search, 1.0 in keyword
search and 1.0 in hybrid. Before the identifier backfill, keyword MRR was 0.9167; after it,
0.9375.

**Synonyms.** For CVEs described without their ID, MRR was 0.6666 for semantic, 0.5 for keyword
and 1.0 for hybrid.

**Khmer.** Khmer-only queries score 1.0 with every method. The 3 mixed Khmer + English queries of
set v1 score 1.0 with semantic, 0.6667 with keyword and 0.8333 with hybrid. One of them is an RRF
near-tie loss of 0.000008, explained in the benchmark doc.

**Embedding.** Query embedding took 646 ms on average (p95 755 ms). Batch embedding ran at
1.14 passages/s, or 292 tokens/s.

**HNSW.** Recall against exact search in the top 30 was 1.0, with and without a selective filter.
At 72 vectors the planner prefers an exact sequential scan. Large-scale behaviour is NOT_TESTED.

**Storage.** The database is 21.1 MB. `chunk_embeddings`, including indexes, is 1.47 MB, of
which the HNSW index is 713 KB. Estimated raw vectors are 295 KB.

**Resources.** The embedding container averaged 224 % CPU (peak 594 %) and 1.54 GiB RAM (peak
1.77 GiB). The API used about 520 MiB and PostgreSQL about 122 MiB.

**Not tested:** reranking, BGE-M3 sparse retrieval, GPU, large scale, and LLM answer quality.

## Deliverables

| # | Deliverable | Where |
|---|---|---|
| 1 | Existing architecture audit | [EXISTING_IMPLEMENTATION.md](EXISTING_IMPLEMENTATION.md) |
| 2 | Updated architecture diagrams | [../architecture/](../architecture/SYSTEM_ARCHITECTURE.md), 11 flows in [DATA_FLOW.md](../architecture/DATA_FLOW.md) |
| 3 | Reused components | above |
| 4 | Modified files | above |
| 5 | New files | above |
| 6 | Database migration summary | above, [DATABASE_SCHEMA.md](../architecture/DATABASE_SCHEMA.md) |
| 7 | Docker deployment instructions | [DOCKER_ARCHITECTURE.md](../architecture/DOCKER_ARCHITECTURE.md), [../deployment.md](../deployment.md), README |
| 8 | API documentation | [../api.md](../api.md) (97 operations) and `/api/docs` |
| 9 | Practical lab documentation | [../labs/](../labs/README.md) (13 labs, Khmer explanations) |
| 10 | Security threat model | [../security/THREAT_MODEL.md](../security/THREAT_MODEL.md) |
| 11 | SBOM and vulnerability reports | `make sbom vuln-scan`; [../../security/vulnerability-reports/SUMMARY.md](../../security/vulnerability-reports/SUMMARY.md) |
| 12 | Automated test results | [../evaluation/TEST_RESULTS.md](../evaluation/TEST_RESULTS.md) |
| 13 | Retrieval benchmark results | [../evaluation/RETRIEVAL_BENCHMARKS.md](../evaluation/RETRIEVAL_BENCHMARKS.md) |
| 14 | Known limitations | below |
| 15 | Remaining tasks | below |
| 16 | Public release readiness | below |

## Known limitations

* No real local LLM was run (no model pulled); local/external answer paths are verified with a mock
  provider and a mocked HTTP transport.
* Gateway runs in `rag-api`, which has an egress network (SSO): external LLM egress restriction relies
  on the host firewall.
* PostgreSQL FTS cannot segment Khmer; Khmer keyword matching is a bigram fallback.
* Reranking and BGE-M3 sparse/multi-vector retrieval are not implemented. CPU-only embeddings.
* Sensitive-data detection and prompt-injection detection are pattern-based and imperfect.
* Latency figures were measured on a heavily shared host: about 30 other projects' containers,
  and the Docker VM had no free swap by the end of the session. Compare latency only between runs
  made at the same time.
* At 72 vectors PostgreSQL prefers exact scans; HNSW behaviour at scale is untested.
* The Celery worker does not hot-reload in development: run `make restart` after code changes.
* The UI header badge read "Phase 1" until the 2026-12-15 rename; it now reads "Education Edition".

## Remaining tasks

1. Refresh the base image (`python:3.12.16-slim-bookworm` is no longer republished with Debian
   fixes): 5 High CVEs with available fixes (PAM, glibc, util-linux ×2, zlib) in all four images.
   Bump to a current patch release or add a package upgrade step, then `make release-build release-gate`.
2. Pull and test a real local model on the target hardware (`make llm-pull`, Ask in Local mode).
3. Push to a remote and run the CI workflow once.
4. Choose a project license (owner decision) and review third-party licenses from the SBOMs.
5. Add automated assertions for the dashboard and security-summary metrics.
6. Dedicated egress proxy for external LLM calls; Cosign signing of release images.
7. Benchmark at larger scale (thousands of chunks) to evaluate HNSW and filtered search.
8. Hash-pin the PyTorch wheel install (Semgrep INFO finding).
9. Free memory on the development VM. AskBase uses about 4.9 GiB of its 7.7 GiB. Keycloak
   (about 0.6 GiB) runs even though SSO is off and could move to a Compose profile; ClamAV uses
   about 0.9 GiB.
10. Recreate the embedding container (`make up`) so that it runs the rebuilt, scanned
    `askbase/embedding` image. The running container still uses the image from before
    `make release-build`.

## Public release readiness

**Not ready for a public release yet.** Ready: retrieval platform, learning UI, docs and labs,
security controls with tests, SBOM/scan tooling, a passing local gate. Blocking: no license chosen;
CI never run; base-image High CVEs to refresh; real local LLM untested; development realm/users and
synthetic seed data must be excluded from any public deployment (they already are in
`compose.prod.yml`). No compliance or certification is claimed.
