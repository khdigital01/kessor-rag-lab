# KESSOR RAG Lab - Docker command wrappers.
# The Docker project, volumes and images keep the legacy internal name "askbase" so existing data keeps
# working; see docs/BRANDING.md.
# Every target runs its dependencies inside containers; the host only needs Docker + Compose v2.
SHELL := /bin/bash
COMPOSE ?= docker compose
PY_IMAGE := python:3.12.16-slim-bookworm
NODE_IMAGE := node:22.23.5-bookworm-slim
DEV_PW = $$(grep '^RAG_DEV_USER_PASSWORD=' .env | cut -d= -f2-)
# The password goes through the environment, not argv, so it never shows up in `ps` output.
API_EXEC = RAG_DEV_USER_PASSWORD="$(DEV_PW)" $(COMPOSE) exec -T -e RAG_DEV_USER_PASSWORD rag-api
PYTEST = pytest -p no:cacheprovider -q

.DEFAULT_GOAL := help
.PHONY: help init env up down build logs ps migrate seed model-prepare fixtures lab-fixtures test test-unit test-integration \
        test-security test-evaluation test-e2e test-web test-all health backup backup-verify restore restore-test \
        lint lock benchmark release-build sbom vuln-scan secrets-scan sast security-report release-gate llm-up llm-down llm-pull monitoring-up monitoring-down restart reset reset-all reindex backfill-identifiers secrets set-clearance

help: ## Show targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

init: env up seed health ## First run: secrets, images, model download, migrations, seed data, health check

env: ## Create .env with random development secrets (inside a container)
	docker run --rm --user "$$(id -u):$$(id -g)" -v "$(CURDIR)":/w -w /w $(PY_IMAGE) python scripts/init/make_env.py .env.example .env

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

lab-fixtures: ## Generate only the SYNTHETIC lab fixtures (MySQL PDF, Khmer MySQL guide, CVE notes, SBOM, injection sample)
	$(COMPOSE) run --rm --no-deps -T --user "$$(id -u):$$(id -g)" -v "$(CURDIR)/tests/fixtures/documents:/out" \
	  -v "$(CURDIR)/scripts:/app/scripts:ro" rag-worker python /app/scripts/fixtures/generate_lab_fixtures.py /out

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

benchmark: ## Keyword vs semantic vs hybrid benchmark with latency, HNSW recall, storage and docker stats (tests/evaluation/results/benchmark-latest.md)
	@out=tests/evaluation/results; stats=$$out/benchmark-docker-stats.jsonl; mkdir -p $$out; : > $$stats; \
	cpu=$$(sysctl -n machdep.cpu.brand_string 2>/dev/null || grep -m1 'model name' /proc/cpuinfo 2>/dev/null | cut -d: -f2- | sed 's/^ *//'); \
	load=$$(sysctl -n vm.loadavg 2>/dev/null | tr -d '{}' | sed 's/^ *//;s/ *$$//' || cut -d' ' -f1-3 /proc/loadavg); \
	others=$$(docker ps --format '{{.Names}}' | grep -vc '^askbase-'); \
	docker info --format '{"ncpu":{{.NCPU}},"mem_total":{{.MemTotal}},"os":"{{.OperatingSystem}}","kernel":"{{.KernelVersion}}","docker":"{{.ServerVersion}}","cpu_model":"'"$$cpu"'","loadavg":"'"$$load"'","other_containers":'"$$others"'}' > $$out/benchmark-host.json; \
	( while ! grep -q '"done"' $$stats; do docker stats --no-stream --format '{{json .}}' askbase-rag-api-1 askbase-rag-embedding-1 askbase-rag-postgres-1 >> $$stats 2>/dev/null; done ) & \
	$(API_EXEC) python /app/scripts/benchmarks/retrieval_benchmark.py; rc=$$?; echo '{"done":true}' >> $$stats; wait; \
	$(COMPOSE) exec -T rag-api python /app/scripts/benchmarks/retrieval_benchmark.py --finalize; exit $$rc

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

backfill-identifiers: ## Recompute the derived exact-identifier column of every chunk revision (idempotent)
	$(COMPOSE) run --rm --no-deps -T rag-migrate python /app/scripts/maintenance/backfill_identifiers.py

reindex: ## Rebuild the HNSW vector and full-text indexes concurrently (no downtime)
	$(COMPOSE) exec -T rag-postgres psql -U postgres -d rag -v ON_ERROR_STOP=1 \
	  -c "REINDEX INDEX CONCURRENTLY chunk_embeddings_hnsw_cosine" -c "REINDEX INDEX CONCURRENTLY chunk_revisions_tsv" \
	  -c "ANALYZE chunk_embeddings; ANALYZE chunk_revisions"

llm-up: ## Start the optional local LLM container (profile "llm"; internal network only)
	$(COMPOSE) --profile llm up -d rag-llm

llm-down: ## Stop the optional local LLM container (keeps downloaded models)
	$(COMPOSE) --profile llm stop rag-llm

llm-pull: ## Download a local model into the llm_models volume: make llm-pull MODEL=<name:tag>
	MODEL="$(MODEL)" $(COMPOSE) --profile llm-pull run --rm rag-llm-pull

# ---------------------------------------------------------------- supply chain (pinned tool images)
SYFT_IMAGE := anchore/syft:v1.57.2
GRYPE_IMAGE := anchore/grype:v0.122.1
GITLEAKS_IMAGE := zricethezav/gitleaks:v8.30.1
SEMGREP_IMAGE := semgrep/semgrep:1.189.0
IMAGE_TAG := $(or $(RAG_IMAGE_TAG),$(shell grep -s '^RAG_IMAGE_TAG=' .env | cut -d= -f2-),dev)
# Release images (compose.yml). For the dev stack pass e.g.
#   make sbom SBOM_IMAGES="askbase/api:dev askbase/embedding:dev askbase/worker-dev:dev askbase/web-dev:dev"
SBOM_IMAGES ?= askbase/api:$(IMAGE_TAG) askbase/worker:$(IMAGE_TAG) askbase/embedding:$(IMAGE_TAG) askbase/web:$(IMAGE_TAG)
SAFE_GIT = -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0='*'

release-build: ## Build the release images (compose.yml only) from freshly pulled bases, no layer cache
	$(COMPOSE) -f compose.yml build --pull --no-cache rag-api rag-worker rag-model-init rag-web

sbom: ## SBOMs (syft JSON, CycloneDX, SPDX) of the source tree and images + model inventory -> security/
	@for img in $(SBOM_IMAGES); do docker image inspect $$img >/dev/null 2>&1 || { \
	  echo "image $$img not found - run 'make build' or pass SBOM_IMAGES=..."; exit 1; }; done
	@mkdir -p security/sbom && rm -f security/sbom/*.json
	docker run --rm -v "$(CURDIR)":/src:ro $(SYFT_IMAGE) scan dir:/src --source-name askbase-source -q \
	  --exclude './.git' --exclude './.env' --exclude './secrets' --exclude './backups' --exclude '**/node_modules' \
	  --exclude './security' -o syft-json > security/sbom/source.syft.json
	@for img in $(SBOM_IMAGES); do n=image-$$(echo $$img | sed 's#^askbase/##; s#[:/]#-#g'); echo "SBOM $$img -> $$n"; \
	  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock:ro $(SYFT_IMAGE) scan docker:$$img -q -o syft-json > security/sbom/$$n.syft.json || exit 1; done
	@for f in security/sbom/*.syft.json; do b=$$(basename $$f .syft.json); \
	  docker run --rm -v "$(CURDIR)/security/sbom":/sbom:ro $(SYFT_IMAGE) convert /sbom/$$b.syft.json -q -o cyclonedx-json > security/sbom/$$b.cdx.json && \
	  docker run --rm -v "$(CURDIR)/security/sbom":/sbom:ro $(SYFT_IMAGE) convert /sbom/$$b.syft.json -q -o spdx-json > security/sbom/$$b.spdx.json || exit 1; done
	$(COMPOSE) exec -T rag-embedding python - < scripts/security/model_inventory.py > security/model-inventory.json

vuln-scan: ## Grype vulnerability scan of every SBOM -> security/vulnerability-reports/*.grype.json
	@mkdir -p security/vulnerability-reports && rm -f security/vulnerability-reports/*.grype.json
	@for f in security/sbom/*.syft.json; do b=$$(basename $$f .syft.json); echo "grype $$b"; \
	  docker run --rm -e GRYPE_DB_CACHE_DIR=/grype-db -v askbase_grype_db:/grype-db -v "$(CURDIR)/security/sbom":/sbom:ro \
	    $(GRYPE_IMAGE) sbom:/sbom/$$b.syft.json -q -o json > security/vulnerability-reports/$$b.grype.json || exit 1; done

secrets-scan: ## Gitleaks over git history and the working tree (values redacted) -> security/vulnerability-reports/
	@mkdir -p security/vulnerability-reports
	docker run --rm $(SAFE_GIT) -v "$(CURDIR)":/repo:ro -v "$(CURDIR)/security/vulnerability-reports":/out $(GITLEAKS_IMAGE) \
	  git /repo --config /repo/.gitleaks.toml --redact --no-banner --exit-code 0 --report-format json --report-path /out/gitleaks-git.json
	docker run --rm -v "$(CURDIR)":/repo:ro -v "$(CURDIR)/security/vulnerability-reports":/out $(GITLEAKS_IMAGE) \
	  dir /repo --config /repo/.gitleaks.toml --redact --no-banner --exit-code 0 --report-format json --report-path /out/gitleaks-dir.json

sast: ## Semgrep static analysis (registry rules downloaded, no metrics, code never uploaded) -> security/vulnerability-reports/
	@mkdir -p security/vulnerability-reports
	docker run --rm -v "$(CURDIR)":/src:ro -w /src $(SEMGREP_IMAGE) semgrep scan --metrics=off --disable-version-check --quiet \
	  --config p/python --config p/typescript --config p/dockerfile --json \
	  --exclude node_modules --exclude .next --exclude test-results --exclude playwright-report --exclude security \
	  > security/vulnerability-reports/semgrep.json || test -s security/vulnerability-reports/semgrep.json

security-report: ## Summarize SBOM, vulnerability, secret and SAST results -> security/vulnerability-reports/SUMMARY.md
	docker run --rm --user "$$(id -u):$$(id -g)" -v "$(CURDIR)":/w -w /w $(PY_IMAGE) python scripts/security/summarize_scans.py

release-gate: lint test test-integration test-security sbom vuln-scan secrets-scan sast ## Tests + scans; fails on secrets, Semgrep ERROR or unexcepted Critical with a fix
	docker run --rm --user "$$(id -u):$$(id -g)" -v "$(CURDIR)":/w -w /w $(PY_IMAGE) python scripts/security/summarize_scans.py --gate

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
	@[ "$(CONFIRM)" = "yes" ] || { echo "This deletes the KESSOR RAG Lab database, queue and object storage volumes (Docker project askbase). Re-run with CONFIRM=yes."; exit 1; }
	$(COMPOSE) down --remove-orphans
	docker volume rm askbase_postgres_data askbase_redis_data askbase_storage_data askbase_web_next_cache 2>/dev/null || true

reset-all: ## DESTRUCTIVE: delete every volume of this project, including the downloaded model (CONFIRM=yes)
	@[ "$(CONFIRM)" = "yes" ] || { echo "This deletes all KESSOR RAG Lab volumes (Docker project askbase) including the model. Re-run with CONFIRM=yes."; exit 1; }
	$(COMPOSE) down -v --remove-orphans
