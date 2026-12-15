# System architecture

KESSOR RAG Lab (full name: KESSOR RAG Practical Lab Kit, Education Edition) is a self-hosted,
Docker-based retrieval platform with an optional, policy-gated answer step.

* **Phase 1 (complete, default):** ingestion → tokenization → chunking → local BGE-M3 embeddings →
  PostgreSQL/pgvector + full-text search → semantic, keyword and hybrid (RRF) retrieval, with a
  learning UI and retrieval evaluation. No language model is involved.
* **Phase 2 (implemented, off by default):** context builder, prompt builder, security gateway,
  prompt preview, local or external LLM providers, cited answers, request traces.
* **Phase 3 (in place):** SBOMs, vulnerability, secret and static scans, model inventory, release
  gate, threat model and policies.

Every component runs locally in Docker. No cloud service is required. Detailed service and
network diagrams: [../architecture.md](../architecture.md). Step-by-step flows:
[DATA_FLOW.md](DATA_FLOW.md).

## Logical view

```mermaid
flowchart LR
  user([Browser]) -->|HTTPS| proxy[rag-proxy]
  proxy --> web[rag-web<br/>Next.js: Search Lab, Learning Lab,<br/>Ask, Chunking Studio, Security]
  proxy --> api[rag-api<br/>FastAPI]
  subgraph api_modules [rag-api modules]
    search[retrieval<br/>semantic · keyword · RRF]
    lab[lab<br/>tokenizer · embedding inspectors]
    gw[llm<br/>context builder · prompt builder ·<br/>security gateway · providers]
  end
  api --- api_modules
  api --> pg[(PostgreSQL 17 + pgvector<br/>RLS, HNSW, GIN)]
  api --> emb[rag-embedding<br/>BGE-M3 CPU, offline]
  gw -. optional, internal network .-> llm[rag-llm<br/>Ollama profile 'llm']
  gw -. optional, ALLOW_EXTERNAL_LLM .-> ext[(External LLM API)]
  api --> redis[(Redis)]
  redis -.-> worker[rag-worker<br/>scan · parse · chunk · embed]
  worker --> pg
  worker --> emb
  worker --> s3[(Object storage)]
  worker --> clam[ClamAV]
```

## Component map

| Brief component | Code | Notes |
|---|---|---|
| Docker deployment | `compose.yml`, `compose.dev.yml`, `compose.prod.yml`, `Makefile` | [DOCKER_ARCHITECTURE.md](DOCKER_ARCHITECTURE.md) |
| PDF extraction | `packages/parsers/pdf_parser.py` | page metadata, OCR (Tesseract eng+khm), `ocr_required` failure, repeated header/footer removal |
| Document processing | `packages/parsers/*`, `packages/parsers/postprocess.py`, `packages/shared/text.py` | NFC, whitespace, paragraphs, headings, tables, Khmer |
| Tokenizer / token counting | `packages/shared/tokenizer.py` (`TokenCounter`) | real `tokenizer.json` of the pinned BGE-M3 revision |
| Tokenizer Inspector | `apps/api/app/routers/lab.py` `tokenize` | pieces, IDs, Unigram scores |
| Chunking | `packages/chunking/*` | 9 strategies, default heading-aware recursive 500/80 |
| Embeddings | `apps/embedding/app/*`, `apps/worker/app/tasks/embed.py` | 1024-d, normalized, revision checked |
| Embedding Inspector | `apps/api/app/routers/lab.py` `embed` | norm, values, storage estimates |
| Database / pgvector / HNSW / FTS | `infra/migrations/*` | [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) |
| Exact identifiers | `packages/shared/identifiers.py`, migration 0005 | CVE, GHSA, CWE, IPv4/IPv6/CIDR, domains, hashes, versions, packages/purl, error codes |
| Semantic / keyword / hybrid | `packages/retrieval/search.py`, `packages/retrieval/rrf.py`, `apps/api/app/routers/search.py` | RRF k=60, dedupe by chunk ID, deterministic ties |
| Context builder, prompt builder | `packages/llm/context_builder.py`, `packages/llm/prompt_builder.py` | [LLM_GATEWAY.md](LLM_GATEWAY.md) |
| Security gateway | `packages/llm/gateway.py` | policy matrix, redaction, injection flags |
| Providers | `packages/llm/providers/*`, `packages/llm/registry.py` | OpenAI-compatible local/external, mock |
| Chat, preview, traces | `apps/api/app/routers/llm.py`, `packages/llm/pipeline.py`, migration 0006 | `rag_requests` |
| RBAC, tenant isolation | `apps/api/app/deps.py`, `infra/migrations/sql/0002_security.sql` | PostgreSQL RLS |
| Evaluation | `packages/retrieval/evaluation.py`, `scripts/benchmarks/retrieval_benchmark.py` | Recall/Precision@K, MRR, nDCG, latency, CPU/RAM |
| SBOM and scans | `Makefile` (`sbom`, `vuln-scan`, `secrets-scan`, `sast`, `release-gate`), `scripts/security/*`, `security/` | [../../security/README.md](../../security/README.md) |
| UI | `apps/web/src/app/(app)/*` | Search Lab, Learning Lab, Ask, Security |

## Design principles

* **Retrieval stands alone.** Phase 2 is additive; with `LLM_ENABLED=false` nothing changes.
* **Authorization in the database.** Tenant, knowledge base, classification and ACL filters are
  PostgreSQL row-level security, applied inside the retrieval SQL, not in the UI.
* **Measured, not assumed.** Scores, ranks, token counts and timings shown in the UI come from
  the actual run; learning tools read the real tokenizer and model.
* **One path to a model.** All generative calls go through the gateway. Retrieved text is data.
* **Infrastructure-neutral.** Any Docker host; S3-compatible storage; OIDC optional; no
  cloud-specific dependency.

## Known architectural limitations

* The gateway runs inside `rag-api`, which has an egress network for SSO; external LLM egress
  control therefore depends on the host firewall (see [LLM_GATEWAY.md](LLM_GATEWAY.md)).
* PostgreSQL's text search does not segment Khmer words; Khmer keyword matching uses grapheme
  bigrams and is weaker than semantic search for Khmer (measured in
  [../evaluation/RETRIEVAL_BENCHMARKS.md](../evaluation/RETRIEVAL_BENCHMARKS.md)).
* CPU-only embedding image; GPU acceleration is future work.
* Reranking is a skipped stage (no reranker configured); BGE-M3 sparse and multi-vector retrieval
  are not implemented (and are not the same thing as PostgreSQL full-text search).
