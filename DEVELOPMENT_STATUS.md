# Development status — AskBase, Phase 1

> **Renamed on 2026-12-15:** AskBase is now **KESSOR RAG Lab**. This page records work done under the
> old name and keeps it. Internal identifiers that still use `askbase` are listed in
> [docs/BRANDING.md](docs/BRANDING.md).

> **Renamed on 2026-11-30.** This project was previously called "DPcloud RAG Knowledge Engine". It
> is not being built for DPcloud, so it is now **AskBase**: Docker project `askbase`, login realm
> `askbase`, default organization `main`, bucket `askbase-documents`, and the synthetic sample
> content describes a fictional provider "ExampleCloud". All suites below were re-run after the
> rename on a freshly reset database (model and virus signatures were copied, not re-downloaded).

Last verified: 2026-11-30 (UTC), after the rename, on a freshly reset database (`make reset CONFIRM=yes && make up && make seed`)
on Docker Desktop 29.2.1, linux/amd64, 16 CPUs, 7.6 GB VM memory, no GPU.
All data used is synthetic.

## Milestones

| # | Milestone | Status | Acceptance evidence |
|---|---|---|---|
| 1 | Docker foundation | Done | `docker compose up -d --build` starts 11 services + 4 one-shot init containers; `make health` passes 10/10; OIDC sign-in works (browser flow and bearer) |
| 2 | Document management | Done | upload → ClamAV → storage → sandboxed extraction for PDF, DOCX, XLSX, CSV, HTML, JSON, TXT, Markdown; integration test `test_upload_extract_and_review_required` |
| 3 | Chunking Studio | Done | 9 strategies, token-accurate offsets, preview/compare, edit/split/merge/approve with revisions; `/chunking-studio`; unit + integration tests |
| 4 | Local embeddings | Done | BGE-M3 on CPU (pinned revision `5617a9f6`, safetensors SHA-256 verified), batch jobs, pgvector HNSW, atomic publish; offline check passes |
| 5 | Search Lab | Done | vector, keyword, hybrid (RRF), compare, feedback, saved queries, export, context preview; `/search-lab` |
| 6 | Security and evaluation | Done | 35 security tests, RLS at the database level, evaluation framework with measured metrics, backup/restore tested, monitoring profile configured |

## Test results (executed)

| Suite | Command | Result |
|---|---|---|
| Python unit (parsers, Khmer text, tokens, chunking, security controls, connectors, RRF, metrics, password hashing) | `make test-unit` | **78 passed** |
| Embedding service unit (stub model) | `make test-unit` | **5 passed** |
| Web unit (vitest) | `make test-web` | **18 passed** |
| Integration (PostgreSQL, pgvector, Redis, Celery, storage, real BGE-M3, full pipeline, revisions, version activation, deletion) | `make test-integration` | **16 passed** |
| Security (local sign-in, lockout, forced password change, session revocation, CSRF, RBAC, clearance, ACL + revocation, cross-org, DB RLS, append-only audit, stale embeddings, deletion, malware, disguised files, zip bomb, macros, HTML scripts, SSRF) | `make test-security` | **46 passed**, 2 skipped (SSO browser tests skip while SSO is off; with `RAG_AUTH_SSO_ENABLED=true` they pass: 5/5) |
| Offline embedding container | `make test-security` | **passed** (no outbound connectivity, hub downloads disabled) |
| Retrieval evaluation | `make test-evaluation` | **2 passed** (metrics below) |
| Health check | `make health` | **10/10 pass** |
| Backup + checksum verification + restore test | `make backup`, `make backup-verify`, `make restore-test` | **passed** — restored counts equal live counts (48 documents, 61 chunks, 56 vectors, 232 audit events at the time), RLS on 26 tables, all vectors 1024-d |
| Lint | `make lint` | **all checks passed** |
| Browser end to end (Playwright, Chromium, 14 acceptance steps, local sign-in) | `make test-e2e` | **1 passed** (all 14 steps) |

Mocked versus real: only the embedding-service unit tests use a stub model. Every other test
uses real containers (real PostgreSQL/pgvector, Redis, Celery worker, SeaweedFS, ClamAV,
Keycloak and the real BGE-M3 model).

## Sign-in (added 2026-11-29)

Company SSO is not available yet, so sign-in uses **local accounts** (username and password,
PBKDF2-SHA256, lockout, forced change of temporary passwords, session revocation on password
change). Administrators create accounts and reset passwords in `/admin/users`. The first
administrator `admin` is created from `RAG_BOOTSTRAP_ADMIN_PASSWORD` (development `.env`) or the
`bootstrap_admin_password` secret (production). **Single sign-on stays implemented** behind
`RAG_AUTH_SSO_ENABLED` (off by default) and was verified working when switched on.

## Retrieval evaluation (measured, synthetic data)

Dataset `AskBase synthetic retrieval set v1`: 19 queries (13 English, 3 Khmer, 3 mixed)
covering VPS networking, SSH, CPU, disk, DNS, VPC, Kubernetes, WAF, DDoS and S3, with graded
section-level judgments. Index coverage 100 % (11 documents, 46 searchable chunks).

| k | method | P@k | R@k | MRR | nDCG@k | mean latency | p95 |
|---|---|---|---|---|---|---|---|
| 10 | vector | 0.184 | 1.000 | 1.000 | 0.950 | 255 ms | 548 ms |
| 10 | keyword | 0.174 | 0.974 | 0.947 | 0.928 | 39 ms | 46 ms |
| 10 | hybrid | 0.184 | 1.000 | 0.974 | 0.946 | 267 ms | 366 ms |
| 5 | vector | 0.347 | 0.974 | 1.000 | 0.944 | 250 ms | 409 ms |
| 5 | keyword | 0.337 | 0.947 | 0.947 | 0.926 | 39 ms | 44 ms |
| 5 | hybrid | 0.358 | 0.974 | 0.974 | 0.940 | 256 ms | 332 ms |

By language (hybrid, k=10): English MRR 1.00, Khmer MRR 1.00, mixed MRR 0.83. The only
imperfect query is the mixed `VPS មិនអាចភ្ជាប់ internet បាន` (relevant section at rank 2, behind
the Khmer SSH section that shares "cannot connect").

Precision@k is low by construction (each query has 1–2 relevant sections in a small corpus).
Latency includes query embedding on CPU (about 150–250 ms). These numbers describe this
synthetic set only and are **not** a claim about production retrieval quality. Full reports:
`tests/evaluation/results/latest.md`, `latest.json`, `acceptance-queries.json`.

### Acceptance query (hybrid, top 3)

| Query | 1 | 2 | 3 |
|---|---|---|---|
| Customer cannot connect to VPS through SSH. | VPS Troubleshooting Guide › 2. SSH Connection Failure (p. 1) | Khmer VPS guide › SSH section | Ticket SYN-1001 |
| មិនអាចភ្ជាប់ទៅ VPS តាម SSH បានទេ (Khmer) | Khmer VPS guide › SSH section | VPS Troubleshooting Guide › 2. SSH Connection Failure | Ticket SYN-1001 |
| SSH timeout នៅលើ VPS (mixed) | Khmer VPS guide › SSH section | VPS Troubleshooting Guide › 2. SSH Connection Failure | Ticket SYN-1001 |

## End-to-end

Playwright spec `tests/e2e/specs/acceptance.spec.ts` drives the real UI as `manager.dev`:
sign in through Keycloak, create a knowledge base, upload the synthetic VPS troubleshooting
PDF, wait for scanning and extraction, preview chunks in Chunking Studio, change size/overlap
and regenerate, edit a chunk, approve all, embed and publish, search in Search Lab, open the
source document, compare methods, delete the document and confirm it is no longer retrieved.

Result: **passed** — all 14 steps in 27.5 s against the freshly reset stack. Screenshots:
`tests/e2e/screenshots/dashboard.png`, `chunking-studio.png`, `search-lab.png`.

The runner image is built from the pinned Node base (`tests/e2e/Dockerfile`) and installs only
the Chromium build matching `@playwright/test` 1.65.1, instead of the 2 GB all-browsers image.

## Delivered

**Docker services** (`compose.yml`): rag-proxy, rag-web, rag-api, rag-worker, rag-scheduler,
rag-postgres, rag-redis, rag-embedding, rag-storage, rag-keycloak, rag-clamav; one-shot
rag-certs-init, rag-model-init, rag-migrate, rag-storage-init; optional rag-prometheus,
rag-grafana, rag-otel (`compose.monitoring.yml`); rag-e2e (profile `e2e`).

**Migrations**: `0001` schema (32 tables, HNSW, GIN full-text and trigram indexes, composite
ownership keys), `0002` row-level security, authorization functions and grants, `0003` roles
and permissions. Bootstrap: organizations, embedding model registration, default chunking
configuration.

**API**: 79 operations under `/api/v1` (list in `docs/api.md`, OpenAPI at `/api/docs`).

**Frontend pages**: /login, /dashboard, /knowledge-bases, /knowledge-bases/[id], /documents,
/documents/upload, /documents/[id], /chunking-studio, /embedding-jobs, /search-lab, /evaluation,
/connectors, /settings, /admin/users, /admin/roles, /admin/security, /admin/audit, /admin/system;
English and Khmer UI, light and dark themes.

**Security controls**: see `docs/security.md` (each control is mapped to the test that verifies it).

## Defects found and fixed during verification

| Defect | Fix |
|---|---|
| Worker enqueued a task before committing its job row; an embedding job could stay queued | `enqueue_after_commit` + tasks retry briefly when the job is not yet visible |
| Min-size merge could fold a small section into the previous topic | merges only within the same heading path |
| PDF bullet glyphs extracted as `(cid:127)`, hiding lists | known bullet CIDs mapped; pages dominated by unmapped glyphs are OCRed |
| Deleted documents still returned metadata and chunks | 404 for content endpoints; tombstone only with `include_deleted` for auditors/managers |
| Setting a document ACL could lock out the manager setting it | caller is kept on the ACL |
| Fixture connector ingested its own `.meta.json` sidecars | sidecars skipped (unit test added) |
| Redis restart failed after the first start (root `chown` without capabilities) | Redis runs as its own non-root user |
| Docker default address pools exhausted on the host | fixed subnets via `RAG_SUBNET_PREFIX` |
| Chunking Studio token histogram rendered empty bars | bar columns get full height |
| E2E step 6 could read the previous preview (race) | waits until the new preview replaces the old one |

## Known limitations

* Parsing runs in a resource-limited subprocess inside the worker container, not in a separate
  network-less container (recommended for production; see `docs/security.md`).
* Keyword search for Khmer uses hashed grapheme-cluster bigrams, not a Khmer word segmenter.
  Khmer fixtures are synthetic and need review by native speakers; Khmer OCR quality on real
  scans has not been measured.
* Headings in PDFs are detected from font sizes; PDFs without size differences produce flat sections.
* Search latency is dominated by CPU query embedding (about 0.2–0.3 s). Measured batch
  embedding throughput on this development machine (6 torch threads, shared CPU): about
  2.3 chunks/s at ~116 tokens and 0.5 chunks/s at ~510 tokens, so embedding 10,000 default-size
  chunks takes roughly 5–6 hours. Size production CPU accordingly or schedule backfills.
* The monitoring profile is configured and its compose file validates, but it was not run to
  completion in this session (the host was shut down during the image pull).
* The UI uses the operating system's Khmer font. macOS and Windows include one; Linux desktops
  need a Khmer font package (for example `fonts-khmeros`). The Playwright runner has none, so
  Khmer text in the e2e screenshots renders as separate glyphs.
* The development frontend shows the Next.js dev-tools badge; the production image does not.
* Development login over plain HTTP works only on `localhost` (Keycloak marks cookies Secure);
  use the HTTPS listener for other hostnames.
* `next build` output and Playwright run on amd64 here; arm64 is expected to work (all images
  are multi-arch) but was not executed.

## Blockers (integration contracts not provided)

* Company SSO: issuer, client registration and the claims carrying organization, roles and
  clearance. Local accounts are used meanwhile; switching to SSO is a configuration change.
* Existing AskBase knowledge base and ticket system: endpoints, schemas and credentials
  (connector interfaces exist and return "contract not provided").
* S3 endpoint, bucket and credentials for production.
* Production host sizing and firewall egress rules.

## Next

Phase 2 preparation (not started): a local LLM adapter behind `KnowledgeRetriever` and
the existing context-package builder, answer citation checks, and the evaluation of answer
quality on real (approved) production content.
