# Data flow

One diagram per step of the pipeline. Everything up to "prompt construction" runs inside the
Docker deployment; the only step that can leave it is the optional external LLM call, and only
after the security gateway allows it. Services are described in
[SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md).

## 1. Document ingestion

```mermaid
flowchart TD
  U[Upload or connector item] --> V{Validate<br/>permission, size, extension = magic bytes,<br/>archive and macro checks}
  V -- rejected --> X[4xx + audit event]
  V --> Q[quarantine/ in object storage<br/>SHA-256, duplicate check per KB]
  Q --> AV[ClamAV INSTREAM scan]
  AV -- infected --> QQ[quarantined/, never parsed]
  AV -- clean --> P[Sandboxed parser subprocess<br/>PDF · DOCX · TXT · MD · HTML · JSON · CSV · XLSX]
  P --> OCR{PDF page has<br/>no usable text?}
  OCR -- OCR enabled --> T[Tesseract eng+khm]
  OCR -- OCR off / page limit --> F[failed: ocr_required<br/>never an empty 'success']
  T --> N
  OCR -- text layer ok --> N[Normalize: NFC, whitespace, paragraphs, headings,<br/>tables; repeated header/footer lines removed;<br/>Khmer marks and technical identifiers kept]
  N --> S[Sections + pages + offsets to PostgreSQL<br/>sensitive-data flags]
  S --> C[Chunking → review → embedding → publish]
```

Metadata kept per document: ID, organization (tenant), knowledge base (collection), original
filename, MIME type, size, SHA-256, version, source URI, upload time, owner, classification, ACL,
processing status and error code.

## 2. Tokenization

```mermaid
flowchart LR
  T["Text: 'MySQL refuses'"] --> TK[BGE-M3 tokenizer<br/>tokenizer.json, Unigram, 250 002 entries<br/>pinned revision, local file]
  TK --> P["Pieces: ▁MySQL · ▁refuse · s<br/>IDs 157146 · 128120 · 7<br/>+ &lt;s&gt; (0) and &lt;/s&gt; (2) when special tokens are added"]
  P --> ID[Token IDs = positions in the vocabulary]
  P --> SC[Unigram scores = log-probabilities<br/>used to choose the segmentation]
  ID --> CNT[Token count = len(IDs)<br/>chunk sizes, overlap, budgets]
  ID -. not the same as .-> E[Embedding vector<br/>1024 floats]
```

The pieces above are the real output of the pinned tokenizer for `MySQL refuses` (3 content
tokens, 5 with `<s>`/`</s>`; Unigram scores −13.902755, −13.655518, −5.072622), measured
2026-12-13 with the Tokenizer Inspector (`POST /api/v1/lab/tokenize`), which always shows the live
result. Khmer example: `MySQL បដិសេធការតភ្ជាប់` → `▁MySQL · ▁ · បដិសេធ · ការ · ត · ភ្ជាប់` (6 tokens). Token IDs identify
vocabulary entries; scores drive segmentation; neither is a vector or a similarity.

## 3. Chunking

```mermaid
flowchart TD
  D[Extracted document<br/>sections, pages, offsets] --> CFG[Configuration<br/>strategy, CHUNK_SIZE_TOKENS=500, CHUNK_OVERLAP_TOKENS=80<br/>validated: overlap < size, size fits model limit]
  CFG --> ST{Strategy}
  ST --> H[heading_recursive (default)]
  ST --> R[recursive (LangChain splitter, BGE-M3 length)]
  ST --> FX[fixed_token]
  ST --> HP[heading · paragraph · table · ticket · parent_child · semantic]
  H & R & FX & HP --> CH[Chunks: text, token count, page start/end,<br/>heading path, char offsets, checksum]
  CH --> LIM{embedding input incl. special tokens<br/>> 8192?}
  LIM -- yes --> W[warning; embedding service rejects,<br/>never silently truncates]
  LIM -- no --> REV[Chunking Studio: preview, compare, edit, approve]
```

Every strategy keeps page spans, so chunking is page-aware in its metadata; there is no
"one chunk per page" strategy.

## 4. Embedding

```mermaid
flowchart LR
  A[Approved chunk revision] --> J[Embedding job<br/>batches, retries, progress]
  J --> E[rag-embedding<br/>BAAI/bge-m3, CPU, offline<br/>internal network only]
  E --> V[1024 floats, L2-normalized<br/>model + revision returned]
  V --> CHK{dimension = 1024<br/>revision = registered?}
  CHK -- no --> ERR[job fails]
  CHK -- yes --> DB[(chunk_embeddings<br/>vector 1024, keyed by revision + checksum)]
```

Storage per vector: raw Float32 `1024 × 4 = 4 096 bytes`; pgvector logical value
`4 × 1024 + 8 = 4 104 bytes`. Table, TOAST and HNSW index sizes are measured separately (see
[../evaluation/RETRIEVAL_BENCHMARKS.md](../evaluation/RETRIEVAL_BENCHMARKS.md)).

## 5. User search

```mermaid
sequenceDiagram
  participant B as Browser
  participant A as rag-api
  participant E as rag-embedding
  participant P as PostgreSQL (RLS)
  B->>A: POST /api/v1/search/{semantic|keyword|hybrid}
  A->>A: session, CSRF, search.execute, rate limit, validate query
  A->>P: BEGIN; set app.org_id, user, roles, clearance (transaction-local)
  A->>E: embed query (semantic, hybrid)
  E-->>A: 1024-d vector + revision (409 if revision differs from the index)
  A->>P: semantic top 30 / keyword top 30 (RLS inside the same SQL)
  A->>A: RRF (hybrid), deterministic order
  A-->>B: chunks, sources, pages, scores, ranks, timings
```

## 6. Hybrid retrieval

```mermaid
flowchart TD
  Q[Question] --> QE[BGE-M3 query vector]
  Q --> QK[tsquery english + simple<br/>+ exact identifiers: CVE, IP, hash, version, purl, error code<br/>+ Khmer n-grams]
  QE --> SEM["Semantic: ORDER BY embedding <=> q<br/>HNSW cosine, ef_search, iterative scan<br/>similarity = 1 − distance · top 30"]
  QK --> KW["Keyword: ts_rank_cd + 1.0 × exact identifier matches<br/>GIN tsvector + GIN identifiers · top 30"]
  SEM --> F["RRF(chunk) = Σ 1 / (60 + rank)<br/>missing from a list → contributes 0"]
  KW --> F
  F --> D[Deduplicate by chunk ID<br/>ties: score, best rank, chunk ID]
  D --> TOP[Top HYBRID_TOP_K = 20]
```

## 7. LLM prompt construction

```mermaid
flowchart LR
  R[Authorized ranked results] --> S[Screen: classify, redact, injection flags]
  S --> CB[Context builder<br/>FINAL_TOP_K=5, de-duplicate,<br/>destination-model token budget]
  CB --> PB[Prompt builder]
  PB --> M1[system: instructions<br/>sources are untrusted data]
  PB --> M2[user: &lt;source id=S1 title page&gt;…&lt;/source&gt; + question]
  M1 & M2 --> PAY[Outbound payload: model, messages,<br/>max_tokens, temperature, stream]
  PAY -. never contains .-> NO[vectors · token IDs · vocabulary ·<br/>whole documents · diagnostics · credentials]
```

## 8. Local LLM processing

```mermaid
sequenceDiagram
  participant A as rag-api (gateway)
  participant L as rag-llm (Ollama, ai_network only)
  A->>A: policy: local, llm.use, classification ≤ allowed
  A->>L: POST /v1/chat/completions (approved payload)
  L-->>A: answer text + usage
  A->>A: validate citations against S1..Sn
  Note over A,L: rag-llm has no internet route. If it fails: llm_error + evidence, no external fallback.
```

## 9. External LLM transmission

```mermaid
sequenceDiagram
  participant A as rag-api (gateway)
  participant FW as Host firewall allow-list
  participant X as External provider
  A->>A: ALLOW_EXTERNAL_LLM=true? llm.external? no credentials? classification public?
  alt any check fails
    A-->>A: deny, nothing sent, reasons recorded
  else all pass
    A->>FW: HTTPS to the provider API host only
    FW->>X: approved, redacted payload
    X-->>A: answer + usage
    A->>A: validate citations, record external_transmission=true
  end
```

Data sent to an external provider is processed and possibly retained under that provider's terms
and jurisdiction. See [../security/EXTERNAL_LLM_POLICY.md](../security/EXTERNAL_LLM_POLICY.md).

## 10. Security gateway

```mermaid
flowchart TD
  IN[Question · history · selected sources] --> CL[Classify each part<br/>user text: internal / confidential if personal / restricted if credentials<br/>source: its document classification, unknown → restricted]
  CL --> MAX[Request classification = most restrictive]
  MAX --> DEST{Destination}
  DEST -- none --> OK0[allow: retrieval only]
  DEST -- local --> LP{llm.use?<br/>public/internal → allow<br/>confidential → clearance ≥ 2<br/>restricted → deny unless explicitly enabled}
  DEST -- external --> XP{ALLOW_EXTERNAL_LLM · llm.external ·<br/>no credentials · public only}
  LP --> RED[Redact credentials, personal data]
  XP --> RED2[Redact credentials, personal data,<br/>private IPs, internal hosts, customer IDs]
  RED & RED2 --> DEC[Decision + reasons + redaction counts<br/>+ injection flags → trace and audit]
```

## 11. Tenant isolation

```mermaid
flowchart LR
  subgraph Request
    S[Session → user, organization, roles, clearance]
  end
  S --> TX[Transaction-local settings<br/>app.org_id, app.user_id, app.role_ids, app.clearance]
  TX --> RLS{PostgreSQL row-level security<br/>role rag_app: no BYPASSRLS}
  RLS --> D[documents: same org AND KB visible AND<br/>classification ≤ clearance AND ACL]
  D --> C[chunks, revisions, embeddings, sections:<br/>visible only if the parent document is]
  C --> OUT[Semantic, keyword and hybrid search,<br/>chat, preview and traces see only these rows]
  X[Organization B rows] -. no rows returned .-> RLS
```

The tenant comes from the authenticated session, never from a request field. Without context
every query returns zero rows (`test_database_rls_without_context_returns_nothing`).
