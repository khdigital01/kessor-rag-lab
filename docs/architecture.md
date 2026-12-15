# Architecture

> Phase 2 and the full architecture set (system view, 11 data-flow diagrams, database schema,
> Docker, LLM gateway) are in [architecture/](architecture/SYSTEM_ARCHITECTURE.md). This page
> describes the Phase 1 services, which are unchanged.

KESSOR RAG Lab, Phase 1: a self-hosted platform that turns your documents into reviewed,
searchable vector and keyword indexes. Phase 1 stops at **ranked knowledge chunks with
source references**. By default no generative model is used; Phase 2 adds an optional,
policy-gated answer step ([architecture/LLM_GATEWAY.md](architecture/LLM_GATEWAY.md)).

## Mapping to the reference RAG flow

| Reference step | KESSOR RAG Lab component | Phase |
|---|---|---|
| Internal documents | Uploads and connectors, after validation, malware scan and private storage | 1 |
| Sentence extraction and chunking | Sandboxed parsers (OCR for scans) and the chunking engine, reviewed in Chunking Studio | 1 |
| Chunk vectorization | `rag-embedding`: BAAI/bge-m3 on CPU, 1024 dimensions, offline | 1 |
| Vector DB | PostgreSQL 17 + pgvector 0.8 (HNSW, cosine) with full-text index and row-level security | 1 |
| Vectorize the question | Same embedding service, called by `rag-api` | 1 |
| Data acquisition (x most similar) | Vector, keyword and hybrid (RRF) search in the Search Lab | 1 |
| Prompt with embedded data | `POST /api/v1/search/context-preview` (assembled, displayed, never sent) | 1 (preview) |
| LLM and answer | Optional, off by default: `/api/v1/chat` through the security gateway to a local (or approved external) model, with validated citations | 2 |

## Services

```mermaid
flowchart LR
  user([Browser]) -->|HTTPS| proxy[rag-proxy<br/>NGINX]
  proxy -->|/| web[rag-web<br/>Next.js]
  proxy -->|/api| api[rag-api<br/>FastAPI]
  proxy -->|/auth| kc[rag-keycloak<br/>OIDC]
  api -->|OIDC backchannel| kc
  api --> pg[(rag-postgres<br/>pgvector)]
  api --> redis[(rag-redis)]
  api --> s3[(rag-storage<br/>S3)]
  api -->|query embedding| emb[rag-embedding<br/>BGE-M3 CPU]
  api -. Celery tasks .-> redis
  redis -.-> worker[rag-worker<br/>Celery]
  sched[rag-scheduler<br/>Celery beat] -.-> redis
  worker --> pg
  worker --> s3
  worker -->|INSTREAM| clam[rag-clamav]
  worker -->|batch embedding| emb
  kc --> pg
```

| Service | Role | Image |
|---|---|---|
| rag-proxy | Reverse proxy, TLS, security headers, rate limits; the only service with published ports | nginx 1.30.8 |
| rag-web | Next.js UI (dev: hot reload; prod: standalone build) | node 22.23.5 |
| rag-api | REST API, OIDC session (BFF), RBAC, chunk management, search, evaluation | python 3.12.16 |
| rag-worker | Malware scan orchestration, sandboxed parsing/OCR, chunking, embedding jobs, connectors | python 3.12.16 + Tesseract (eng, khm) |
| rag-scheduler | Celery beat: connector schedules, stuck-job recovery, purge, retention | worker image |
| rag-postgres | PostgreSQL 17 + pgvector 0.8.7 | pgvector/pgvector:0.8.7-pg17-bookworm |
| rag-redis | Celery broker, sessions, idempotency, rate limits | redis 7.4.12 |
| rag-embedding | Local BGE-M3 dense embeddings on CPU (no internet) | python 3.12.16 + torch 2.15 CPU |
| rag-storage | S3-compatible object storage for development (SeaweedFS 4.55, Apache-2.0) | chrislusf/seaweedfs:4.55 |
| rag-keycloak | Development OIDC provider with realm, roles and synthetic users | keycloak 26.8.2 |
| rag-clamav | Local malware scanner | clamav 1.4.7 (LTS) |
| rag-prometheus / rag-grafana / rag-otel | Optional monitoring profile | prom 3.15.1 / grafana 12.4.16 / otel 0.165.0 |

One-shot initialization services: `rag-certs-init` (development TLS certificate),
`rag-model-init` (download, verify and convert the pinned model), `rag-migrate` (Alembic +
bootstrap), `rag-storage-init` (private bucket).

## Ingestion flow

```mermaid
flowchart TD
  A[Upload / connector item] --> B{Validate: permission, size,<br/>extension + magic bytes,<br/>archive-bomb & macro checks}
  B -- rejected --> X[400/413/415 + audit]
  B --> C[Store in quarantine/ prefix<br/>status uploaded]
  C --> D[rag-worker: ClamAV INSTREAM<br/>status scanning]
  D -- infected --> Q[Move to quarantined/<br/>status quarantined, audit]
  D -- clean --> E[Move to originals/<br/>SHA-256 recorded]
  E --> F[Sandboxed parser subprocess<br/>CPU/memory/file limits, scrubbed env<br/>OCR for scanned pages]
  F --> G[Normalize NFC, detect language,<br/>sensitive-content scan,<br/>sections and pages]
  G --> H[Extraction artifact to S3,<br/>text + sections to PostgreSQL<br/>status extracted]
  H --> I[Draft chunk set<br/>default: heading-aware recursive 500/80<br/>status review_required]
  I --> J[Chunking Studio:<br/>preview, compare, edit, split, merge,<br/>exclude, approve]
  J --> K[Embedding job: BGE-M3 batches<br/>vectors keyed by revision + checksum]
  K --> L[Publish: atomic swap of the<br/>searchable chunk set<br/>status indexed]
```

Knowledge bases with **auto-publish** approve and publish automatically after extraction
(used by the synthetic seed data). Every stage writes progress and a processing log
(`processing_events`) without document content.

## Retrieval flow

```mermaid
sequenceDiagram
  participant U as Search Lab
  participant A as rag-api
  participant E as rag-embedding
  participant P as PostgreSQL (RLS)
  U->>A: POST /api/v1/search/hybrid (session cookie + CSRF)
  A->>A: authenticate, RBAC search.execute, rate limit
  A->>P: BEGIN; set app.org_id, user, roles, clearance
  A->>E: embed query (local, CPU)
  E-->>A: 1024-d normalized vector (+ model revision)
  A->>P: vector top-30 (HNSW cosine, iterative scan) — RLS filters org, KB, classification, ACL
  A->>P: keyword top-30 (tsvector + exact technical tokens + Khmer n-grams) — same RLS
  A->>A: Reciprocal Rank Fusion (k=60) -> top 10
  A->>P: record search_test_run + results (for feedback/evaluation)
  A-->>U: ranked chunks with source references, scores, timings
```

## Network segmentation

```mermaid
flowchart LR
  subgraph edge_network
    proxy --- web & api & kc[keycloak]
  end
  subgraph data_network [data_network — internal]
    pg[(postgres)] --- redis[(redis)] --- s3[(storage)]
  end
  subgraph ai_network [ai_network — internal]
    emb[embedding]
  end
  subgraph worker_network [worker_network — internal]
    clam[clamav]
  end
  api --- data_network & ai_network & worker_network
  worker --- data_network & ai_network & worker_network
  worker --- app[application_network: connector egress]
  clam --- upd[clamav_update: signature egress]
  init[rag-model-init] --- md[model_download: one-shot egress]
```

* Only `rag-proxy` publishes ports (127.0.0.1 in development; 80/443 in production).
* `data_network`, `ai_network`, `worker_network` and `monitoring_network` are Docker
  `internal` networks: no route to the internet. The embedding service is offline at runtime
  (`make test-security` proves it).
* Docker networks are not a data-sovereignty guarantee. Production egress must also be
  restricted at the host firewall (see `docs/deployment.md`).
* Subnets are fixed (`RAG_SUBNET_PREFIX`, default `10.231`) so the stack does not depend on
  Docker's default address pools.

## Key decisions

| Decision | Reason |
|---|---|
| Backend-for-frontend OIDC (authorization code + PKCE in `rag-api`, HttpOnly session cookie, CSRF header) | Tokens never reach browser JavaScript; one place to enforce sessions. Bearer tokens are also accepted for API clients and tests. |
| Authorization data in PostgreSQL, enforced by row-level security | Organization isolation and document ACLs hold even if an endpoint forgets a filter. The API role has no `BYPASSRLS`. |
| Separate DB roles: `rag_migrator` (owner), `rag_app` (API, document-level RLS), `rag_worker` (worker, org-level RLS) | Least privilege; the worker processes documents for the organization but never answers user searches. |
| Chunk revisions + checksum-matched embeddings + `published_revision_id` | Edited text can never be served with a stale vector; the previous approved revision stays searchable until its replacement is embedded. |
| Chunk sets (draft / published / superseded) | Previews and re-chunking never touch the searchable version; publishing swaps atomically. |
| Hybrid search with RRF | Vector search handles paraphrases and Khmer/English cross-lingual queries; keyword search catches exact error codes, IPs and ports. |
| Khmer keyword matching via hashed grapheme-cluster bigrams | PostgreSQL does not segment Khmer words; ASCII hash tokens make matching independent of the database locale. |
| SeaweedFS instead of MinIO for development S3 | MinIO community images are no longer published; SeaweedFS is Apache-2.0. Production points at external S3. |
| sentence-transformers used directly in `rag-embedding`; LangChain `Embeddings`/`BaseRetriever` adapters in the API | Precise control of token limits, batching and model verification in the service; LangChain interfaces for Phase 2. `langchain-community` is not installed (not needed; smaller attack surface). |
| Model weights converted to safetensors during preparation | Runtime never unpickles model files. |
