<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/kessor-rag-lab-logo-dark.svg">
    <img src="docs/assets/kessor-rag-lab-logo.svg" alt="KESSOR RAG Lab" width="440">
  </picture>
</p>

<p align="center"><b>Build Your Own AI. Own Your Data.</b></p>

# KESSOR RAG Lab

**KESSOR RAG Practical Lab Kit · Education Edition** · [kessor.net](https://kessor.net)

A Docker-based educational RAG lab for hands-on learning in tokenization, chunking, BGE-M3
embeddings, pgvector, hybrid search, LLM integration, data masking, AI orchestration and
cybersecurity.

You run every step of Retrieval-Augmented Generation (RAG) on your own machine and can inspect
it: from extracting a PDF, through tokens, chunks and vectors, to ranked search results and the
exact prompt a language model would receive. Retrieval works fully without any language model.
Answer generation is optional and off by default.

```
Documents ─► validate ─► malware scan ─► store ─► extract (+OCR) ─► clean ─► chunk ─► review in Chunking Studio
          ─► local BGE-M3 embeddings (CPU) ─► PostgreSQL + pgvector ─► keyword / semantic / hybrid (RRF) search
          ─► [optional] context builder ─► security gateway ─► local LLM (or approved external LLM) ─► cited answer
```

## What you can learn

| Topic | Where in the app | Status |
|---|---|---|
| Document extraction (PDF with page numbers, DOCX, TXT, Markdown, HTML, JSON, CSV; scanned PDFs flagged as OCR required) | Documents · [Lab 01](docs/labs/01-pdf-extraction.md) | Available |
| Tokenization and vocabulary inspection (real BGE-M3 token IDs and Unigram scores) | Learning Lab → Tokenizer · [Lab 02](docs/labs/02-tokenizer.md) | Available |
| Token counting | [Lab 03](docs/labs/03-token-counting.md) | Available |
| Chunking and overlap | Chunking Studio · [Lab 04](docs/labs/04-chunking.md) | Available |
| BGE-M3 embeddings and cosine similarity | Learning Lab → Embedding · [Lab 05](docs/labs/05-embedding.md) | Available |
| PostgreSQL and pgvector (HNSW index) | [Lab 06](docs/labs/06-pgvector.md) | Available |
| Keyword, semantic and hybrid search | Search Lab · [Labs 07–09](docs/labs/09-hybrid-search.md) | Available |
| Reciprocal Rank Fusion | Learning Lab → RRF, Search Lab | Available |
| Prompt preview (the exact payload, never sent) | Ask RAG · [Lab 10](docs/labs/10-context-builder.md) | Available |
| Optional LLM integration (local or external) | Ask RAG · [Lab 11](docs/labs/11-llm-integration.md) | Available, off by default; tested with a mock model only |
| Data masking (passwords, keys, personal data) | Ask RAG → Prompt Preview | Basic: pattern-based redaction |
| RAG security (classification, prompt-injection flags, tenant isolation) | Administration → Security · [Lab 12](docs/labs/12-security.md) | Available |
| SBOM and software supply chain security | `make sbom`, `make release-gate` · [Lab 13](docs/labs/13-sbom.md) | Available (command line) |
| AI orchestration (agents, multi-step workflows) | — | Planned |
| Reranking, BGE-M3 sparse retrieval | — | Planned |

All 13 labs have Khmer explanations. Measured results are in
[docs/evaluation](docs/evaluation/TEST_RESULTS.md).

## Principles

* **Docker-based and self-hosted.** Every component runs in containers on your own machine or
  server. Nothing else is installed on the host.
* **Your data, in your country.** We recommend deploying on **DP CLOUD**, the local cloud in
  Cambodia: with a DP CLOUD server, DP CLOUD S3 and external AI left off, your documents, chunks
  and vectors stay in Cambodia. The lab has no dependency on any provider, so it also runs on a
  laptop (for testing), an on-premises server or any other Ubuntu server.
* **CPU-compatible.** All core exercises run on a CPU. No GPU is needed.
* **No mandatory external AI service.** Embeddings and search run locally and offline after the
  model is downloaded once. External language models stay off unless an administrator enables
  them (`ALLOW_EXTERNAL_LLM=false` by default).
* **For education and research.** All documents, users and questions in this repository are
  synthetic.

## Quick start (your computer, for testing)

Requirements: Docker Engine or Docker Desktop with Compose v2 (about 6 GB of memory for
Docker), Git. Nothing else on the host. To run the lab for a class, a team or real documents,
deploy it on a server instead: see [Deploy on DP CLOUD](#deploy-on-dp-cloud-recommended).

```bash
git clone <repository-url> kessor-rag-lab && cd kessor-rag-lab
make init
```

`make init` creates `.env` with random development secrets, builds and starts the stack
(migrations, bucket, certificate and the pinned BGE-M3 download run as one-shot containers),
loads the synthetic seed data through the real pipeline and runs the health check.

Then open **http://localhost:18080** and sign in with a username and password:

* `manager.dev` (or any synthetic user in [docs/deployment.md](docs/deployment.md#development))
  with the password in `.env` → `RAG_DEV_USER_PASSWORD`;
* or the first administrator `admin` with `.env` → `RAG_BOOTSTRAP_ADMIN_PASSWORD` (you must
  choose a new password at first sign-in).

Sign-in uses local accounts until company SSO is ready. Single sign-on (OIDC) is still built in:
set `RAG_AUTH_SSO_ENABLED=true` in `.env` and run `docker compose up -d` to add the
"Sign in with Company SSO" button.

Without Make:

```bash
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD":/w -w /w python:3.12.16-slim-bookworm python scripts/init/make_env.py .env.example .env
docker compose up -d --build
RAG_DEV_USER_PASSWORD="$(grep ^RAG_DEV_USER_PASSWORD .env | cut -d= -f2-)" docker compose exec -e RAG_DEV_USER_PASSWORD rag-api python /app/scripts/init/seed_dev.py
docker compose exec rag-api python /app/scripts/healthcheck.py
```

## Deploy on DP CLOUD (recommended)

For a class, a team or real documents, run the lab on a server. We recommend **DP CLOUD**, the
local cloud in Cambodia:

| Where | Use it for |
|---|---|
| **DP CLOUD server** (Ubuntu) | The full lab over HTTPS on your own domain. Your documents stay inside Cambodia. |
| **DP CLOUD S3** | Many documents: the original files go to a private DP CLOUD S3 bucket ([compose.external-s3.yml](compose.external-s3.yml)). |
| Your computer | Testing only ([Quick start](#quick-start-your-computer-for-testing)). |

Step by step: **[Install on an Ubuntu server (DP CLOUD)](docs/install/UBUNTU.md)**. It covers
server size, Docker, HTTPS, production settings, DP CLOUD S3, first sign-in and backups.

## Commands

| Make | Docker Compose equivalent | Purpose |
|---|---|---|
| `make init` | see above | first run |
| `make up` / `make down` | `docker compose up -d --build` / `docker compose down` | start / stop (volumes kept) |
| `make build` | `docker compose build` | build images |
| `make logs s=rag-worker` | `docker compose logs -f rag-worker` | follow logs |
| `make migrate` | `docker compose run --rm rag-migrate` | migrations and bootstrap |
| `make seed` | `docker compose exec rag-api python /app/scripts/init/seed_dev.py` | synthetic data |
| `make model-prepare` | `docker compose run --rm rag-model-init` | download and verify the model |
| `make test` | `docker compose run --rm --no-deps rag-worker pytest /app/repo-tests/unit` (+ embedding and web unit tests) | unit tests |
| `make test-integration` | `docker compose exec rag-api pytest /app/repo-tests/integration` | real services |
| `make test-security` | `docker compose exec rag-api pytest /app/repo-tests/security` + offline check | security |
| `make test-evaluation` | `docker compose exec rag-api pytest /app/repo-tests/evaluation` | retrieval metrics |
| `make test-e2e` | `docker compose --profile e2e run --rm rag-e2e` | browser end to end |
| `make health` | `docker compose exec rag-api python /app/scripts/healthcheck.py` | health of every component |
| `make backup` / `make restore` / `make restore-test` | `bash scripts/backup/backup.sh` … | backup and restore (Docker only) |
| `make monitoring-up` | `docker compose -f compose.yml -f compose.dev.yml -f compose.monitoring.yml --profile monitoring up -d` | optional monitoring |
| `make secrets` | see Makefile | production Docker secrets |
| `make set-clearance USER=… LEVEL=… REASON=…` | see Makefile | break-glass clearance change (operator, audited) |
| `make lab-fixtures` | see Makefile | regenerate the synthetic lab documents (MySQL PDF, Khmer guide, advisories, SBOM, injection sample) |
| `make benchmark` | see Makefile | keyword vs semantic vs hybrid: Recall/Precision@K, MRR, nDCG, latency, CPU/RAM, storage |
| `make backfill-identifiers` | see Makefile | recompute the exact-identifier column (idempotent) |
| `make llm-pull MODEL=…` / `make llm-up` / `make llm-down` | `--profile llm-pull` / `--profile llm` | optional local LLM (Ollama, internal network only) |
| `make release-build` / `make sbom` / `make vuln-scan` / `make secrets-scan` / `make sast` / `make security-report` / `make release-gate` | pinned Syft, Grype, Gitleaks, Semgrep containers | supply chain and release gate |

Tests that need credentials read `RAG_DEV_USER_PASSWORD` from `.env` (the Makefile passes it).

## Endpoints

| URL | What |
|---|---|
| http://localhost:18080 | web application (through `rag-proxy`) |
| http://localhost:18080/api/docs | OpenAPI documentation |
| https://localhost:18443 | same, over TLS with a development certificate |
| http://localhost:18080/auth/admin/ | Keycloak admin console (development only) |

Only the proxy publishes ports, bound to 127.0.0.1.

## Repository layout

```
compose.yml, compose.dev.yml, compose.prod.yml, compose.monitoring.yml, Makefile, .env.example
apps/api        FastAPI service (auth, knowledge bases, documents, chunking, search, evaluation, admin)
apps/worker     Celery worker and beat (scan, parse, chunk, embed, connectors, maintenance)
apps/embedding  Local BGE-M3 embedding service (CPU, offline)
apps/web        Next.js frontend
packages/       shared (config, DB, models, storage, text), parsers, chunking, retrieval, security, connectors
infra/          postgres, nginx, keycloak, storage, monitoring, migrations (Alembic + SQL)
scripts/        init, models, fixtures, backup, restore, security checks, health check
tests/          unit, integration, security, evaluation, e2e, fixtures (synthetic)
packages/llm    context builder, prompt builder, security gateway, providers (Phase 2)
security/       SBOMs, vulnerability reports, policies, model inventory
docs/           architecture, labs, security, evaluation, audit, api, deployment
```

Python unit tests live in `tests/unit` (shared by the API and worker images) rather than
`apps/api/tests`, because most of them test the shared packages.

## Documentation

* [Architecture](docs/architecture.md) — services, data flows, networks, decisions (Mermaid diagrams)
* [Database](docs/database.md) — schema, row-level security, roles, versioning invariants
* [API](docs/api.md) — authentication, conventions, endpoint list
* [Chunking](docs/chunking.md) — strategies, configuration, lifecycle, Khmer handling
* [Security](docs/security.md) — controls, tests, egress policy, limitations
* [Install on an Ubuntu server (DP CLOUD)](docs/install/UBUNTU.md) — step by step, with HTTPS and DP CLOUD S3
* [Deployment](docs/deployment.md) — development, production, company SSO, backup, monitoring
* [Development status](DEVELOPMENT_STATUS.md) — Phase 1 milestones and limitations
* [Branding](docs/BRANDING.md) — names, logo, colors and legacy internal identifiers
* [Architecture set](docs/architecture/SYSTEM_ARCHITECTURE.md) — [data flow](docs/architecture/DATA_FLOW.md) (11 diagrams), [database schema](docs/architecture/DATABASE_SCHEMA.md), [Docker](docs/architecture/DOCKER_ARCHITECTURE.md), [LLM gateway](docs/architecture/LLM_GATEWAY.md)
* [Practical labs](docs/labs/README.md) — 13 hands-on labs with Khmer explanations
* [Security docs](docs/security/THREAT_MODEL.md) — threat model, [data classification](docs/security/DATA_CLASSIFICATION.md), [external LLM policy](docs/security/EXTERNAL_LLM_POLICY.md), [privacy](docs/security/PRIVACY.md); [supply chain](security/README.md)
* [Evaluation](docs/evaluation/TEST_RESULTS.md) — test results and [retrieval benchmarks](docs/evaluation/RETRIEVAL_BENCHMARKS.md)
* [Audit](docs/audit/EXISTING_IMPLEMENTATION.md) — Phase 0 audit and the [implementation report](docs/audit/IMPLEMENTATION_REPORT.md)
* [Cybersecurity roadmap](docs/roadmap/CYBERSECURITY_ROADMAP.md) — Phase 4 extension interfaces

## Data

All documents, tickets, users and evaluation queries in this repository are **synthetic**.
No production endpoints, schemas, credentials or confidential content are included.

## Names inside the code

The project was called AskBase during development. To keep existing installations and their data
working, some internal identifiers keep that name:

* the Docker project `askbase`, with containers `askbase-rag-*` and volumes `askbase_*`;
* the images `askbase/*`;
* the sign-in realm `askbase` and the storage bucket `askbase-documents`.

You never need to type these to use the lab. [docs/BRANDING.md](docs/BRANDING.md) lists every
one, with the reason it stays.

## License

No license has been chosen yet. Until one is added, no rights to reuse the code are granted.

---

<p align="center"><a href="https://kessor.net">KESSOR.NET</a> · Independent Technology &amp; Knowledge Sharing<br>Learn. Build. Secure. Share.</p>
