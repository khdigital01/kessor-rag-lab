# Docker architecture

Everything runs in Docker Compose v2. The host needs only Docker; every Make target runs its tools
in containers. Operations detail (TLS, production secrets, firewall, upgrades):
[../deployment.md](../deployment.md).

## Files and profiles

| File / profile | Purpose |
|---|---|
| `compose.yml` | base: all services, networks, volumes, hardening, release image names |
| `compose.dev.yml` | development overlay (`COMPOSE_FILE` in `.env`): hot reload, source bind mounts, tests mounted read-only |
| `compose.prod.yml` | production overlay: Docker secrets (`*_FILE`), standalone web build, no dev tooling |
| `compose.monitoring.yml`, profile `monitoring` | Prometheus, Grafana, OpenTelemetry collector (optional) |
| profile `llm` | `rag-llm` (Ollama 0.40.22): local language model, **internal `ai_network` only** |
| profile `llm-pull` | `rag-llm-pull`: one-shot model download on the `model_download` egress network |
| profile `e2e` | `rag-e2e`: Playwright tests |

The default `make up` starts no LLM and needs no GPU and no API key.

## Services

| Service | Image | Networks | Hardening |
|---|---|---|---|
| rag-proxy | nginx 1.30.8-alpine | edge | read-only rootfs; the only published ports (127.0.0.1:18080/18443 in dev) |
| rag-web | askbase/web (node 22.23.5) | edge | caps dropped, non-root (uid 10001); runtime image has no npm/npx/corepack |
| rag-api | askbase/api (python 3.12.16) | edge, application, data, ai, worker | read-only rootfs, caps dropped, non-root, 900 MB |
| rag-worker / rag-scheduler | askbase/worker (+ Tesseract eng/khm) | data, worker, ai, application (worker) | read-only rootfs, caps dropped, non-root; parsers in a resource-limited subprocess |
| rag-embedding | askbase/embedding (torch 2.15 CPU) | ai (internal) | read-only rootfs, caps dropped, `HF_HUB_OFFLINE=1`, model volume read-only, 4 GB |
| rag-postgres | pgvector/pgvector:0.8.7-pg17-bookworm | data (internal) | no published port |
| rag-redis | redis 7.4.12-alpine | data (internal) | caps dropped, non-root |
| rag-storage | chrislusf/seaweedfs 4.55 | data (internal) | private bucket |
| rag-clamav | clamav 1.4.7 | worker (internal), clamav_update | signature egress only |
| rag-keycloak | keycloak 26.8.2 | edge, data | development SSO (optional) |
| rag-llm (profile) | ollama/ollama 0.40.22 | ai (internal) | caps dropped, `no-new-privileges`, `RAG_LLM_MEM_LIMIT` (4g) |
| one-shot: rag-migrate, rag-model-init, rag-storage-init, rag-certs-init | api / embedding images | data / model_download | run once and exit |

Health: Dockerfile `HEALTHCHECK`s for api, web, embedding and worker; compose health checks for
postgres, redis, storage, keycloak, clamav, proxy, scheduler. `GET /api/v1/health` (liveness) and
`GET /api/v1/ready` (database, embedding model and tokenizer ready) for orchestration.

## Networks

```mermaid
flowchart LR
  subgraph edge_network
    proxy --- web & api & kc[keycloak]
  end
  subgraph data_network [data_network · internal]
    pg[(postgres)] --- redis[(redis)] --- s3[(storage)]
  end
  subgraph ai_network [ai_network · internal]
    emb[embedding] --- llm[rag-llm · optional]
  end
  subgraph worker_network [worker_network · internal]
    clam[clamav]
  end
  api --- data_network & ai_network & worker_network
  worker --- data_network & ai_network & worker_network
  api & worker --- app[application_network · egress: SSO, connectors, optional external LLM]
  init[rag-model-init / rag-llm-pull] --- md[model_download · one-shot egress]
```

Internal networks have no route to the internet: the embedding model and the local LLM cannot
send data out even if compromised. Docker networks are not a sovereignty guarantee on their own;
restrict `application_network` destinations at the host firewall
([../security.md](../security.md#production-egress-policy-enforce-at-the-host-firewall)).

## Volumes (persistent)

`postgres_data`, `redis_data`, `storage_data` (documents), `model_cache` (BGE-M3, read-only at
runtime), `clamav_db`, `proxy_certs`, `web_next_cache`, `llm_models` (profile `llm`). The release
scans use one more named volume, `askbase_grype_db` (vulnerability database cache).
`make down` keeps all volumes; only `make reset CONFIRM=yes` / `make reset-all CONFIRM=yes` delete
data, and they touch only this project's volumes.

## Model bootstrap and offline operation

```bash
make up            # first run: rag-model-init downloads the pinned BGE-M3 revision
                   # (model_download network), verifies SHA-256 / git blob hashes from
                   # scripts/models/bge-m3.manifest.json, converts weights to safetensors
make model-prepare # the same step on demand (idempotent)
```

After this one-time step the stack runs offline: `rag-embedding` loads from the read-only volume
with `HF_HUB_OFFLINE=1` on an internal network (`make test-security` proves it cannot reach the
internet). The tokenizer files are prepared in the same step, so the Tokenizer Inspector works
without loading the full model. For an air-gapped host, populate the `model_cache` volume from a
reviewed copy and block `model_download`.

Local LLM (optional): `make llm-pull MODEL=<name>` (one-shot egress), then `make llm-up`; the
runtime itself has no internet route.

## Images and releases

* Base images and tools are pinned by version (no `latest`): python 3.12.16-slim-bookworm, node
  22.23.5-bookworm-slim, nginx 1.30.8, postgres/pgvector 0.8.7-pg17, redis 7.4.12, ollama 0.40.22,
  syft v1.57.2, grype v0.122.1, gitleaks v8.30.1, semgrep 1.189.0. Python dependencies are pinned
  with constraints files.
* `make release-build` builds the four release images (`askbase/api`, `askbase/worker`,
  `askbase/embedding`, `askbase/web`) from freshly pulled bases without layer cache, so Debian
  security updates are included. `RAG_IMAGE_TAG` sets the tag.
* `make release-gate` then runs tests and supply-chain scans ([../../security/README.md](../../security/README.md)).

## Backup and restore

`make backup` (databases, objects, configuration, model metadata → `backups/<timestamp>` with
checksums), `make backup-verify BACKUP=…`, `make restore-test BACKUP=…` (restores into a throwaway
database and compares counts), `make restore BACKUP=… CONFIRM=yes`. Details in
[../deployment.md](../deployment.md).

## Resource notes (measured on the development host)

Peak RAM during the benchmark: embedding ≈ 1.7 GiB, API ≈ 0.55 GiB, PostgreSQL ≈ 0.12 GiB. The
embedding service is CPU-bound; see [../evaluation/RETRIEVAL_BENCHMARKS.md](../evaluation/RETRIEVAL_BENCHMARKS.md).
