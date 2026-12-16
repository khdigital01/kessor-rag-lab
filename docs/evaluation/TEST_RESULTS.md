# Test results

Run date: 2026-12-13, on the development stack (`compose.yml` + `compose.dev.yml`), Docker Desktop
VM with 16 vCPUs and 7.7 GiB RAM on an Intel Core i9-9880H MacBook, shared with about 30 other
projects' containers (host load average ≈ 8–10 during the runs). All data is synthetic.

## Suites

| Suite | Command | Baseline (before changes) | Final | Status |
|---|---|---|---|---|
| Lint | `make lint` | pass | All checks passed | pass |
| Python unit | `make test-unit` | 78 passed | **118 passed** | pass |
| Embedding service unit | (part of `make test-unit`) | 5 passed | **5 passed** | pass |
| Web unit (vitest) | `make test-web` | 18 passed | **18 passed** | pass |
| Web type check | `npx tsc --noEmit` in rag-web | — | 0 errors | pass |
| Integration | `make test-integration` | 16 passed | **23 passed** | pass |
| Security | `make test-security` | 46 passed, 2 skipped | **53 passed, 2 skipped** + offline embedding check | pass |
| Retrieval evaluation | `make test-evaluation` | 2 passed | **2 passed** | pass |
| Browser end to end (Playwright) | `make test-e2e` | 1 passed | **2 passed** | pass |
| Health | `make health` | 10/10 PASS | **10/10 PASS** | pass |
| Supply chain | `make sbom vuln-scan secrets-scan sast security-report` | not available | gate **PASS** (0 blocking) | pass |
| CI workflow | `.github/workflows/release-gate.yml` | not available | not run (no remote) | NOT_TESTED |

The 2 skipped security tests are the SSO browser-flow tests, skipped because `AUTH_SSO_ENABLED=false`
(local accounts are the default).

New tests added by this work:

* `tests/unit/test_identifiers_and_rrf.py` (9), `tests/unit/test_extraction_and_tokenizer_lab.py` (6),
  `tests/unit/test_llm_gateway.py` (18 + 4 parametrized cases);
* `tests/integration/test_llm_mock_e2e.py` (6), `tests/integration/test_pipeline.py::test_worker_writes_exact_identifiers`;
* `tests/security/test_llm_gateway_live.py` (7);
* `tests/e2e/specs/learning-and-ask.spec.ts` (Learning Lab, Search Lab explanations, Ask retrieval-only, Prompt Preview, trace).

## Brief tests A–L

| Test | What was verified | Evidence | Status |
|---|---|---|---|
| A Tokenization | `MySQL refuses` → `▁MySQL`(157146) `▁refuse`(128120) `s`(7), 3 content tokens, scores read from `tokenizer.json`; Khmer example | `test_tokenizer_inspector_reads_real_ids_and_scores`, `test_tokenizer_inspector_khmer` (assert against the pinned tokenizer, not hardcoded IDs), e2e | pass |
| B Chunking | sizes, overlap, no content loss (coverage), offsets, token limits, validation overlap < size | `tests/unit/test_chunking.py` (15), `test_preview_does_not_write` | pass |
| C Embedding | 1024 dims, finite values, L2 norm 1, revision recorded, query/index revision match (409), storage formula | `apps/embedding/tests` (5), `test_embedding_service_real_model`, `test_approve_embed_publish_and_search` (one model revision), e2e Embedding Inspector | pass |
| D Keyword | exact CVE, GHSA, CWE, IPs (no prefix matches), hashes, versions, purls, error codes; worker writes identifiers | `test_identifiers_and_rrf.py`, `test_worker_writes_exact_identifiers`, benchmark `exact-*` categories | pass |
| E Semantic | synonyms: "MySQL refuses connections." vs "Database connection rejected." 0.833, vs "Cannot connect to database server." 0.745, unrelated 0.344 | Embedding Inspector (measured), benchmark `synonym` category | pass |
| F Hybrid | both engines execute (`retrievers`), RRF math with 1-based ranks, missing rank = 0, dedupe, deterministic ties | `test_rrf_formula_one_based_ranks_and_missing_lists`, `test_rrf_deduplicates_and_breaks_ties_deterministically`, e2e (`retrievers`, why-selected) | pass |
| G Khmer | Khmer and mixed queries, cross-language (Khmer ↔ English 0.941) | benchmark by language, `tests/unit/test_text_khmer.py` | measured, see benchmarks |
| H LLM payload | mock provider captures the exact payload: only model, messages, max_tokens, temperature, stream; no vectors, token IDs, internal IDs | `test_payload_contains_only_approved_context_and_required_fields`, `test_external_mock_receives_only_public_content`, `test_preview_never_transmits_and_payload_is_minimal` | pass |
| I External transmission | disabled by default; confidential/restricted denied; secrets block external; no local→external fallback; preview never transmits | `test_external_llm_disabled_by_default`, `test_external_policy_by_classification`, `test_secrets_are_redacted_locally_and_block_external`, `test_local_failure_never_falls_back_to_external` (unit and integration), `test_prompt_preview_with_llm_enabled_still_transmits_nothing` | pass |
| J Tenant isolation | Tenant B data not reachable through semantic, keyword, hybrid, chat, preview, trace, document APIs | `test_cross_organization_isolation`, `test_database_rls_*`, `test_tenant_isolation_of_chat_and_preview`, `test_trace_access_and_minimal_storage` | pass |
| K Prompt injection | injected instructions flagged; cannot change policy, authorize external transmission or call tools | `test_injected_document_cannot_change_policy_or_structure`, `test_injection_can_be_excluded`, `test_prompt_injection_is_flagged_and_cannot_change_policy` | pass |
| L End to end | synthetic MySQL PDF → extraction (header/footer removed, 4 pages) → chunks → embeddings → `MySQL refuses` retrieval-only and Prompt Preview in the browser; local and external LLM modes with **mock** providers | e2e `learning-and-ask.spec.ts`, `test_llm_mock_e2e.py` | pass (mock); **real local LLM NOT_TESTED** |

## Defect found and fixed during verification

The Celery worker had been started before the exact-identifier code was added and does not reload
code automatically, so 15 chunk revisions written by it (all documents seeded on 2026-12-13) had an
empty `identifiers` column. Keyword search still found them through full text, but exact identifier
matching and its score boost did not apply. Fix: worker restarted, `make backfill-identifiers`
(15 revisions updated, 36 now carry identifiers), and the regression test
`test_worker_writes_exact_identifiers` now runs the real worker path. The retrieval benchmark was re-run
after the fix. Lesson recorded in the Makefile help: `make restart` after changing worker code.

A second, smaller defect: `make` passed the development login password to `docker compose exec`
as a command-line argument (`-e RAG_DEV_USER_PASSWORD=<value>`). Any local user could read it in
`ps` output while a test or benchmark ran. The Makefile now puts the value in the environment of
the `docker compose` process and passes only the variable name (`-e RAG_DEV_USER_PASSWORD`).
`make test-security` was re-run after the change: 53 passed, 2 skipped, offline embedding check
passed. The password is a local development credential, but rotate it if other people use this
machine. `make env` does not do this: it leaves an existing `.env` unchanged.

## Screenshots

`tests/e2e/screenshots/`: `dashboard.png`, `search-lab.png`, `learning-lab-tokenizer.png`,
`learning-lab-rrf.png`, `ask-retrieval-only.png`, `ask-prompt-preview.png`, `chunking-studio.png`, `login.png`.

## Rename to KESSOR RAG Lab (2026-12-15)

The visible branding was changed from AskBase to KESSOR RAG Lab
([BRANDING.md](../BRANDING.md)). It was re-validated on the same stack:

| Check | Result |
|---|---|
| `make lint` | All checks passed |
| `make test-unit` | 118 + 5 passed |
| `make test-web` and `tsc --noEmit` | 18 passed, 0 type errors |
| `make test-integration` (run on the pre-rename commit the same day) | 23 passed |
| `make test-security` | 53 passed, 2 skipped (SSO off), offline embedding check passed |
| `make test-e2e` | 2 passed. The new step checks the welcome page, brand header, six tiles, the Planned tile and a tile deep link |
| `make health` | healthy |
| Routes `/`, `/login`, `/dashboard`, `/learning-lab`, `/search-lab`, `/ask`, `/chunking-studio`, `/admin/security` | HTTP 200; an unknown path returns 404 |
| `/api/openapi.json` | title "KESSOR RAG Lab API", 97 operations (unchanged) |
| Published ports | only `rag-proxy`, on `127.0.0.1:18080` and `127.0.0.1:18443` |
| Data | same documents, chunks and embeddings (Docker project and volumes unchanged) |

New screenshots: `tests/e2e/screenshots/welcome.png`; the others were regenerated.

## SBOM page and stored-name rename (2026-12-16)

Same host (MacBook, Docker Desktop VM shared with other projects), stack restarted after a reboot.

| Check | Result |
|---|---|
| Ruff lint, TypeScript `tsc --noEmit` | pass |
| Python unit tests (`make test-unit`) | 118 + 5 passed |
| Web unit tests (`make test-web`) | 18 passed |
| Integration (`make test-integration`) | 23 passed |
| Security (`make test-security`) + offline embedding check | 53 passed, 2 skipped; offline |
| Retrieval evaluation (`make test-evaluation`, renamed dataset looked up by name) | 2 passed |
| Browser end to end (`make test-e2e`) | 4 passed, including the new "stored names use the KESSOR RAG Lab brand" (/settings, /evaluation: no "AskBase") and "SBOM page …" (admin.dev, CycloneDX download) |
| `GET /api/v1/admin/supply-chain` | 200 for admin.dev, 403 for support.dev |
| SBOM download | CycloneDX (`bomFormat` CycloneDX) and SPDX (`SPDX-2.3`) 200; unknown or path-like names 404; unknown format 422 |
| Health (`make health`) | healthy |
| Database text columns containing "askbase" (all tables) | before: chunking configuration names 2, evaluation dataset names 2, user emails 15, SBOM fixture text 1 version; after: only version 1 of the SBOM fixture (1 version, 1 chunk, 1 revision), kept as document history; search uses only the active version 2 (`d.active_version_id = c.document_version_id`) |
