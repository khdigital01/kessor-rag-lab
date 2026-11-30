# AskBase - Docker command wrappers.
# Every target runs its dependencies inside containers; the host only needs Docker + Compose v2.
SHELL := /bin/bash
COMPOSE ?= docker compose
PY_IMAGE := python:3.12.16-slim-bookworm
NODE_IMAGE := node:22.23.5-bookworm-slim
DEV_PW = $$(grep '^RAG_DEV_USER_PASSWORD=' .env | cut -d= -f2-)
API_EXEC = $(COMPOSE) exec -T -e RAG_DEV_USER_PASSWORD="$(DEV_PW)" rag-api
PYTEST = pytest -p no:cacheprovider -q

.DEFAULT_GOAL := help
.PHONY: help init env up down build logs ps migrate seed model-prepare fixtures test test-unit test-integration \
        test-security test-evaluation test-e2e test-web test-all health backup backup-verify restore restore-test \
        lint lock monitoring-up monitoring-down restart reset reset-all reindex secrets set-clearance

help: ## Show targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

init: env up seed health ## First run: secrets, images, model download, migrations, seed data, health check

env: ## Create .env with random development secrets (inside a container)
	docker run --rm -v "$(CURDIR)":/w -w /w $(PY_IMAGE) python scripts/init/make_env.py .env.example .env

secrets: ## Create ./secrets/* Docker secret files for compose.prod.yml (inside a container)
	docker run --rm --user "$$(id -u):$$(id -g)" -v "$(CURDIR)":/w -w /w $(PY_IMAGE) python scripts/init/make_secrets.py secrets

up: ## Start the development stack (migrations, bucket, certificate and model preparation run as one-shot services)
	$(COMPOSE) up -d --build
	@echo "Waiting for the API and the embedding model..."; \
	for i in $$(seq 1 120); do \
	  if $(COMPOSE) exec -T rag-api python -c "import urllib.request as u; u.urlopen('http://rag-embedding:8001/ready', timeout=3); u.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)" >/dev/null 2>&1; then \
	    echo "ready: open http://localhost:$${RAG_HTTP_PORT:-18080}"; exit 0; fi; sleep 5; done; \
	echo "stack not ready yet; check 'make ps' and 'make logs'"; exit 1

down: ## Stop the stack (data volumes are kept)
	$(COMPOSE) down

restart: ## Restart application containers (picks up worker code changes)
	$(COMPOSE) restart rag-api rag-worker rag-scheduler

build: ## Build all images
	$(COMPOSE) build

logs: ## Follow logs (make logs s=rag-worker)
	$(COMPOSE) logs -f --tail=200 $(s)

ps: ## Service status
	$(COMPOSE) ps -a

migrate: ## Run database migrations and bootstrap data
	$(COMPOSE) run --rm rag-migrate

seed: ## Load SYNTHETIC documents, a connector and the evaluation dataset through the real pipeline
	$(API_EXEC) python /app/scripts/init/seed_dev.py

model-prepare: ## Download, verify and convert the pinned BGE-M3 model into the model volume
	$(COMPOSE) run --rm rag-model-init

fixtures: ## Regenerate the synthetic fixture documents
	$(COMPOSE) run --rm --no-deps -T --user "$$(id -u):$$(id -g)" -v "$(CURDIR)/tests/fixtures/documents:/out" rag-worker \
	  python /app/scripts/fixtures/generate_fixtures.py /out

test: test-unit test-web ## Unit tests (Python packages, embedding service, web)

test-all: test test-integration test-security test-evaluation test-e2e ## Every test suite (stack must be running and seeded)

test-unit: ## Python unit tests (parsers, Khmer text, tokens, chunking, security controls, metrics) + embedding API
	$(COMPOSE) run --rm --no-deps -T rag-worker $(PYTEST) /app/repo-tests/unit
	$(COMPOSE) run --rm --no-deps -T rag-embedding python -m pytest -q -p no:cacheprovider /app/tests

test-web: ## Frontend unit tests (vitest, in a Node container)
	docker run --rm -v "$(CURDIR)/apps/web":/app -v rag_web_test_modules:/app/node_modules -w /app $(NODE_IMAGE) \
	  sh -c "npm ci --no-audit --no-fund >/dev/null && npx vitest run"

test-integration: ## Integration tests against the running stack (PostgreSQL, Redis, Celery, storage, embeddings, pipeline)
	$(API_EXEC) $(PYTEST) /app/repo-tests/integration

test-security: ## Security tests against the running stack + offline check of the embedding container
	$(API_EXEC) $(PYTEST) /app/repo-tests/security
	$(COMPOSE) exec -T rag-embedding python - < scripts/security/check_offline_embedding.py

test-evaluation: ## Retrieval evaluation on the synthetic dataset (writes tests/evaluation/results/)
	$(API_EXEC) $(PYTEST) /app/repo-tests/evaluation

test-e2e: ## Browser end-to-end tests (Playwright container)
	$(COMPOSE) --profile e2e run --rm rag-e2e

health: ## Check PostgreSQL, pgvector, Redis, storage, OIDC, API, frontend, worker and the embedding model
	$(COMPOSE) exec -T rag-api python /app/scripts/healthcheck.py

backup: ## Back up databases, objects, configuration and model metadata to backups/<timestamp>
	bash scripts/backup/backup.sh

backup-verify: ## Verify backup checksums (make backup-verify BACKUP=backups/<ts>)
	bash scripts/restore/verify_backup.sh $(BACKUP)

restore: ## Restore a backup into the stack (make restore BACKUP=backups/<ts> CONFIRM=yes)
	BACKUP=$(BACKUP) CONFIRM=$(CONFIRM) bash scripts/restore/restore.sh

restore-test: ## Restore into a throwaway database and compare counts (make restore-test BACKUP=backups/<ts>)
	BACKUP=$(BACKUP) bash scripts/restore/test_restore.sh

set-clearance: ## Break-glass clearance change by an operator (make set-clearance USER=name LEVEL=restricted REASON="...")
	$(COMPOSE) run --rm --no-deps -T -v "$(CURDIR)/scripts:/app/scripts:ro" rag-migrate python /app/scripts/admin/set_clearance.py "$(USER)" "$(LEVEL)" "$(REASON)"

reindex: ## Rebuild the HNSW vector and full-text indexes concurrently (no downtime)
	$(COMPOSE) exec -T rag-postgres psql -U postgres -d rag -v ON_ERROR_STOP=1 \
	  -c "REINDEX INDEX CONCURRENTLY chunk_embeddings_hnsw_cosine" -c "REINDEX INDEX CONCURRENTLY chunk_revisions_tsv" \
	  -c "ANALYZE chunk_embeddings; ANALYZE chunk_revisions"

lint: ## Ruff lint of all Python code
	$(COMPOSE) run --rm --no-deps -T -v "$(CURDIR):/src" -w /src rag-worker ruff check packages apps/api/app apps/worker/app apps/embedding/app scripts tests

lock: ## Write pinned constraints from the built images (reproducible installs)
	$(COMPOSE) run --rm --no-deps -T rag-worker pip freeze --exclude-editable > packages/constraints.txt
	$(COMPOSE) run --rm --no-deps -T rag-embedding pip freeze > apps/embedding/constraints.txt

monitoring-up: ## Start Prometheus, Grafana and the OpenTelemetry collector (optional profile)
	$(COMPOSE) -f compose.yml -f compose.dev.yml -f compose.monitoring.yml --profile monitoring up -d

monitoring-down: ## Stop the monitoring profile
	$(COMPOSE) -f compose.yml -f compose.dev.yml -f compose.monitoring.yml --profile monitoring stop rag-prometheus rag-grafana rag-otel

reset: ## DESTRUCTIVE: delete this project's data (DB, Redis, objects); keeps the model and ClamAV volumes (CONFIRM=yes)
	@[ "$(CONFIRM)" = "yes" ] || { echo "This deletes the AskBase database, queue and object storage volumes. Re-run with CONFIRM=yes."; exit 1; }
	$(COMPOSE) down --remove-orphans
	docker volume rm askbase_postgres_data askbase_redis_data askbase_storage_data askbase_web_next_cache 2>/dev/null || true

reset-all: ## DESTRUCTIVE: delete every volume of this project, including the downloaded model (CONFIRM=yes)
	@[ "$(CONFIRM)" = "yes" ] || { echo "This deletes all AskBase volumes including the model. Re-run with CONFIRM=yes."; exit 1; }
	$(COMPOSE) down -v --remove-orphans
