# AskBase — Phase 1

Private knowledge processing and retrieval for **your organization**. Phase 1 turns
AskBase documents into reviewed, searchable knowledge and lets engineers inspect and measure
retrieval. It does **not** generate answers: there is no LLM in Phase 1.

```
Documents ─► validate ─► malware scan ─► store ─► extract (+OCR) ─► clean ─► chunk ─► review in Chunking Studio
          ─► local BGE-M3 embeddings (CPU) ─► PostgreSQL + pgvector ─► vector / keyword / hybrid search in Search Lab
```

* **Chunking Studio** (`/chunking-studio`): see the source next to its chunks, change the
  strategy, size and overlap, preview and compare configurations, edit, split, merge, exclude
  and approve chunks, inspect revisions, then embed and publish.
* **Search Lab** (`/search-lab`): vector, keyword and hybrid (RRF) retrieval with scores,
  sources, timings, side-by-side comparison, relevance feedback, saved test queries, export and
  a preview of the context a future LLM would receive.
* Everything runs in Docker on CPU, offline after model preparation: local embeddings, local OCR,
  no external AI APIs.

## Quick start

Requirements: Docker Engine or Docker Desktop with Compose v2 (about 6 GB of memory for
Docker), Git. Nothing else on the host.

```bash
git clone <repository> askbase && cd askbase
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
docker run --rm -v "$PWD":/w -w /w python:3.12.16-slim-bookworm python scripts/init/make_env.py .env.example .env
docker compose up -d --build
docker compose exec -e RAG_DEV_USER_PASSWORD="$(grep ^RAG_DEV_USER_PASSWORD .env | cut -d= -f2)" rag-api python /app/scripts/init/seed_dev.py
docker compose exec rag-api python /app/scripts/healthcheck.py
```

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
docs/           architecture, database, api, chunking, security, deployment
```

Python unit tests live in `tests/unit` (shared by the API and worker images) rather than
`apps/api/tests`, because most of them test the shared packages.

## Documentation

* [Architecture](docs/architecture.md) — services, data flows, networks, decisions (Mermaid diagrams)
* [Database](docs/database.md) — schema, row-level security, roles, versioning invariants
* [API](docs/api.md) — authentication, conventions, endpoint list
* [Chunking](docs/chunking.md) — strategies, configuration, lifecycle, Khmer handling
* [Security](docs/security.md) — controls, tests, egress policy, limitations
* [Deployment](docs/deployment.md) — development, production, company SSO, backup, monitoring
* [Development status](DEVELOPMENT_STATUS.md) — milestones, measured test results, limitations

## Data

All documents, tickets, users and evaluation queries in this repository are **synthetic**.
No production endpoints, schemas, credentials or confidential content are included.
