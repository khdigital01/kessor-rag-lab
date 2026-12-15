# Deployment

Everything runs in Docker. The host needs Docker Engine (or Docker Desktop) with Compose v2, and
Git to fetch the repository. No Python, Node.js, PostgreSQL, Tesseract or AI framework is
installed on the host.

## Development

```bash
make init          # = make env up seed health
# or, without make:
cp .env.example .env          # then replace every change-me value
docker compose up -d --build  # COMPOSE_FILE in .env loads compose.dev.yml
```

First start downloads about 4 GB of images and the 2.3 GB BGE-M3 model (`rag-model-init`, once),
and ClamAV fetches its signatures. Open http://localhost:18080 and sign in with a username and
password. Development creates local accounts for these synthetic users (password:
`RAG_DEV_USER_PASSWORD` in `.env`); the same users exist in the development Keycloak realm for
single sign-on and API tokens:

| User | Roles | Clearance |
|---|---|---|
| `manager.dev` | Knowledge Manager, Knowledge Reviewer | confidential |
| `reviewer.dev` | Knowledge Reviewer | internal |
| `support.dev` | Support Engineer | internal |
| `noc.dev` | NOC Engineer | internal |
| `security.dev` | Security Engineer | restricted |
| `admin.dev` | Platform Administrator | internal (deliberately no confidential access) |
| `auditor.dev` | Auditor | internal |
| `readonly.dev` | Read-only User | public |
| `outsider.dev` | Knowledge Manager in the synthetic `acme-test` organization | restricted |

The first administrator `admin` (password `RAG_BOOTSTRAP_ADMIN_PASSWORD`) is also created; it
must change its password at first sign-in.

Keycloak admin console (development only): http://localhost:18080/auth/admin/ with
`RAG_KEYCLOAK_ADMIN` / `RAG_KEYCLOAK_ADMIN_PASSWORD`.

## Sign-in methods

| Method | Setting | Default |
|---|---|---|
| Local username and password (accounts stored in PostgreSQL, PBKDF2-SHA256) | `RAG_AUTH_LOCAL_ENABLED` | on |
| Single sign-on (OIDC authorization code + PKCE) | `RAG_AUTH_SSO_ENABLED`, button text `RAG_SSO_LABEL` | off until company SSO is available |

Both can be on at the same time; the login page shows the form and an "or" SSO button. API
clients can always use OIDC bearer tokens.

Account administration (`/admin/users`, permission `system.configure`): add local users with
roles and clearance (never above your own), reset passwords (a temporary password is shown
once; the user must change it; existing sessions end), disable accounts.

Clearance above the administrator's own (for example the first security officer with
`restricted` clearance) is assigned out of band by an operator, and audited:

```bash
make set-clearance USER=security.officer LEVEL=restricted REASON="Initial security officer"
```

### Resources

Docker Desktop needs about 6 GB of memory for the stack at rest (embedding service about
2.5 GB while embedding, ClamAV about 1 GB, Keycloak about 0.6 GB). Each service has a memory
limit in `compose.yml`. No GPU is used.

### Platforms

All images are multi-architecture (linux/amd64 and linux/arm64). Nothing forces `platform:`;
Apple Silicon and ARM servers run native images, including the CPU-only torch wheel.

### Docker networks

Subnets are `${RAG_SUBNET_PREFIX:-10.231}.1.0/24` to `.9.0/24`. Change `RAG_SUBNET_PREFIX` if
that range is used on your host or VPN.

## Production

Step-by-step guide for an Ubuntu server (we recommend DP CLOUD, the local cloud in Cambodia):
[install/UBUNTU.md](install/UBUNTU.md). The summary:

1. Prepare the host: Docker, a DNS name, a TLS certificate.
2. `make secrets` creates `./secrets/*` (Docker secrets). Put the certificate chain and key in
   `./secrets/tls/tls.crt` and `./secrets/tls/tls.key`.
3. Create `.env` for production values (no `COMPOSE_FILE` dev entry):

   ```bash
   COMPOSE_FILE=compose.yml:compose.prod.yml
   APP_ENV=production
   RAG_PUBLIC_BASE_URL=https://rag.main.internal
   RAG_OIDC_ISSUER=https://askbase.example.internal/auth/realms/askbase   # or the company SSO issuer
   RAG_S3_ENDPOINT_URL=https://<external S3 endpoint>
   RAG_S3_BUCKET=<bucket>
   RAG_DOCUMENT_PURGE_AFTER_DAYS=30
   RAG_AUTH_SYNC_ROLES_FROM_IDP=false
   ```

   Compose still reads the non-secret variables from `.env`; secret values come from `./secrets`.
   For the bundled Keycloak realm import, also export `RAG_OIDC_CLIENT_SECRET=$(cat secrets/oidc_client_secret)`
   for the first start (Keycloak's realm import reads environment variables, not files).
4. `docker compose up -d --build`, then `make health`.

Differences from development: Docker secrets instead of environment secrets; HTTPS on 443 with
HSTS and an HTTP→HTTPS redirect; the Keycloak admin console is blocked on the public listener;
production realm template without synthetic users or the direct-grant client; runtime images
without test tooling and without source mounts; `next start` standalone frontend.

### First administrator

`make secrets` creates `secrets/bootstrap_admin_password`. On first start `rag-migrate` creates
the local account `admin` (`RAG_BOOTSTRAP_ADMIN_USERNAME`) with role Platform Administrator,
clearance `internal`, and a forced password change. Create named accounts for real people and
disable `admin` afterwards.

### Company SSO

Until it is available, leave `RAG_AUTH_SSO_ENABLED=false` and use local accounts. To switch it
on, set `RAG_AUTH_SSO_ENABLED=true` and the variables below. The API speaks standard OIDC. To use company SSO instead of the bundled Keycloak, register a
confidential client with redirect URI `https://<host>/api/v1/auth/callback` and PKCE (S256), and set:

| Variable | Value |
|---|---|
| `OIDC_ISSUER` | SSO issuer (must equal the `iss` claim) |
| `OIDC_INTERNAL_BASE` | issuer URL reachable from the API container |
| `OIDC_AUTHORIZATION_ENDPOINT`, `OIDC_TOKEN_ENDPOINT`, `OIDC_JWKS_URI`, `OIDC_END_SESSION_ENDPOINT` | when the SSO does not follow Keycloak paths |
| `OIDC_AUDIENCE` | audience in access tokens (default `rag-api`) |
| `OIDC_CLIENT_ID`, secret `oidc_client_secret` | client credentials |

Organization comes from a `groups` claim entry `/orgs/<slug>` (default organization otherwise);
roles from realm roles named like the role keys (`knowledge_manager`, …) and clearance from
`clearance_<level>` roles. With `AUTH_SYNC_ROLES_FROM_IDP=false`, roles and clearance are
managed in the application (`/admin/users`) after first sign-in. The exact company SSO claims
are an integration contract still to be provided.

### Object storage

Production can keep documents in an external S3-compatible service such as DP CLOUD S3
(`S3_ENDPOINT_URL`, path-style, Signature Version 4, checksums only when required). The bucket
must be private; enable server-side encryption and versioning on the storage provider's side.

Add [compose.external-s3.yml](../compose.external-s3.yml) after `compose.prod.yml` in
`COMPOSE_FILE`, and put the provider's keys in `secrets/s3_access_key` and
`secrets/s3_secret_key`. The file does two things:
- **Stops the bundled storage:** the `rag-storage` container is not started.
- **Lets `rag-storage-init` reach the provider:** that container creates the bucket and runs
  `make backup` and `make restore`. It normally sits only on the internal `data_network`, which
  has no route out, so the file adds `application_network`.

Tested on 2026-12-15 against an S3-compatible test server outside the stack:
- **Without the file:** the endpoint was unreachable.
- **With the file:** bucket creation, upload, read-back and delete all worked.

## Initialization commands

| Task | Command | Container |
|---|---|---|
| Migrations + bootstrap (orgs, model registration, default chunking config) | `make migrate` | `rag-migrate` (rag_migrator role) |
| Bucket | runs automatically | `rag-storage-init` |
| Model preparation | `make model-prepare` | `rag-model-init` (only service with hub egress) |
| Development seed (synthetic) | `make seed` | `rag-api`, through the real pipeline |
| TLS certificate (development) | runs automatically | `rag-certs-init` |

## Backup and restore

```bash
make backup                                   # backups/<UTC timestamp>/
make backup-verify BACKUP=backups/<ts>        # SHA-256 manifest check
make restore-test  BACKUP=backups/<ts>        # restore into a throwaway, network-less PostgreSQL and compare counts
make restore BACKUP=backups/<ts> CONFIRM=yes  # replace the live database and objects
```

A backup contains `pg_dump` custom-format dumps of the application and Keycloak databases
(documents, versions, chunks, revisions, vectors, chunking configurations, evaluation data,
audit log), all objects (originals and extraction artifacts), readable exports of chunking
configurations and embedding models, the model manifest and preparation record, and the realm
files. Model weights are not backed up; `make model-prepare` restores them from the pinned,
hashed source.

* Retention: `RAG_BACKUP_RETENTION_DAYS` (default 14) applies to local backup directories.
* Encryption: backups contain confidential content. Encrypt before moving them off the host,
  for example `tar -C backups -cz <ts> | age -r <recipient> > <ts>.tar.gz.age`, and keep the
  key outside the backup location.
* Restore testing: run `make restore-test` after each backup policy change and at least monthly.

## Monitoring (optional)

```bash
make monitoring-up     # Prometheus, Grafana on http://localhost:13000, OpenTelemetry collector
```

Prometheus scrapes `rag-api:8000/metrics` and `rag-embedding:8001/metrics` over the internal
monitoring network (the proxy never routes `/metrics`). Grafana has a provisioned
"KESSOR RAG Lab overview" dashboard (search latency by method, request rates, job and queue
gauges, embedding throughput). The collector only logs span summaries locally.

## Upgrading the embedding model

1. Add a new manifest (new key, revision and hashes) and register it as a new `embedding_models`
   row; never reuse a key for a different revision.
2. Prepare it with `rag-model-init`, run the service with the new revision, re-embed approved
   chunks, compare with `make test-evaluation`, then switch `EMBED_MODEL_KEY`.
3. A different dimension needs a migration (new vector column/table and HNSW index).

## Shared servers

When deploying on a host shared with other projects, use a unique Compose project name,
`RAG_SUBNET_PREFIX`, and host ports, and follow the host's deployment rules.
