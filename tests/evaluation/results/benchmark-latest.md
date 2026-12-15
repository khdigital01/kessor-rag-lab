# Retrieval benchmark (2026-12-13T14:45:15Z)

All values were measured on this deployment during this run. Datasets are SYNTHETIC; results describe this lab corpus, not production retrieval quality.

## Environment

- Host CPU: Intel(R) Core(TM) i9-9880H CPU @ 2.30GHz
- Docker VM: 16 CPUs, 7.7 GiB RAM, Docker Desktop, kernel 6.12.69-linuxkit
- Host load average at start: 9.87 8.00 7.71; other running containers on the same Docker VM: 30 (they compete for CPU and affect latency)
- API container Python 3.12.16, platform Linux-6.12.69-linuxkit-x86_64-with-glibc2.36
- Embedding model: bge-m3 @ 5617a9f61b02, dimension 1024
- Search configuration: {"SEMANTIC_TOP_K": 30, "KEYWORD_TOP_K": 30, "HYBRID_TOP_K": 20, "RRF_K": 60, "KEYWORD_EXACT_BOOST": 1.0, "HNSW_EF_SEARCH": 100}

## AskBase synthetic retrieval set v1

19 queries. Index coverage: {'documents': 15, 'indexed_documents': 15, 'document_coverage_pct': 100.0, 'published_set_chunks': 63, 'searchable_chunks': 63, 'chunk_coverage_pct': 100.0}

| method | k | P@k | Recall@k | MRR | nDCG@k | latency mean ms | p50 | p95 |
|---|---|---|---|---|---|---|---|---|
| semantic | 5 | 0.3474 | 0.9737 | 1.0 | 0.9442 | 809.0 | 763.5 | 1329.0 |
| keyword | 5 | 0.3368 | 0.9474 | 0.9211 | 0.9097 | 124.5 | 98.3 | 345.1 |
| hybrid | 5 | 0.3474 | 0.9737 | 0.9737 | 0.9348 | 1189.8 | 1104.9 | 2353.2 |
| semantic | 10 | 0.1842 | 1.0 | 1.0 | 0.9501 | 769.0 | 750.8 | 929.8 |
| keyword | 10 | 0.1737 | 0.9737 | 0.9211 | 0.9118 | 117.9 | 110.9 | 204.0 |
| hybrid | 10 | 0.1842 | 1.0 | 0.9737 | 0.9407 | 1172.7 | 1112.8 | 2014.3 |
| semantic | 20 | 0.0921 | 1.0 | 1.0 | 0.9501 | 1076.8 | 1045.1 | 1611.2 |
| keyword | 20 | 0.0868 | 0.9737 | 0.9211 | 0.9118 | 109.5 | 105.2 | 187.1 |
| hybrid | 20 | 0.0921 | 1.0 | 0.9737 | 0.9407 | 1001.7 | 950.9 | 1384.2 |

### MRR by query category (k=10)

| category | queries | semantic | keyword | hybrid |
|---|---|---|---|---|
| cpu | 2 | 1.0 | 1.0 | 1.0 |
| ddos | 1 | 1.0 | 1.0 | 1.0 |
| disk | 2 | 1.0 | 1.0 | 1.0 |
| dns | 2 | 1.0 | 0.75 | 1.0 |
| kubernetes | 2 | 1.0 | 1.0 | 1.0 |
| s3 | 1 | 1.0 | 0.5 | 1.0 |
| ssh | 4 | 1.0 | 1.0 | 1.0 |
| vpc | 2 | 1.0 | 1.0 | 1.0 |
| vps-network | 2 | 1.0 | 0.75 | 0.75 |
| waf | 1 | 1.0 | 1.0 | 1.0 |

### MRR and Recall@10 by language (k=10)

| language | queries | semantic MRR | keyword MRR | hybrid MRR | hybrid R@10 |
|---|---|---|---|---|---|
| en | 13 | 1.0 | 0.9615 | 1.0 | 1.0 |
| km | 3 | 1.0 | 1.0 | 1.0 | 1.0 |
| mixed | 3 | 1.0 | 0.6667 | 0.8333 | 1.0 |

### Per query, first relevant rank at k=10 (— = none in the top 10)

| query | category | semantic | keyword | hybrid |
|---|---|---|---|---|
| Customer cannot connect to VPS through SSH. | ssh | 1 | 1 | 1 |
| ssh connection refused on port 22 | ssh | 1 | 1 | 1 |
| VPS has no internet access, cannot reach the gateway | vps-network | 1 | 1 | 1 |
| No space left on device | disk | 1 | 1 | 1 |
| server CPU is at 100 percent and very slow | cpu | 1 | 1 | 1 |
| domain names do not resolve but ping to an IP works | dns | 1 | 1 | 1 |
| How do I create a private subnet in my VPC? | vpc | 1 | 1 | 1 |
| ERR-VPC-1042 | vpc | 1 | 1 | 1 |
| pod stuck in CrashLoopBackOff | kubernetes | 1 | 1 | 1 |
| Kubernetes node NotReady | kubernetes | 1 | 1 | 1 |
| WAF blocks legitimate requests with 403 | waf | 1 | 1 | 1 |
| How is a DDoS attack on my website mitigated? | ddos | 1 | 1 | 1 |
| S3 upload fails with AccessDenied 403 | s3 | 1 | 2 | 1 |
| មិនអាចភ្ជាប់ទៅ VPS តាម SSH បានទេ | ssh | 1 | 1 | 1 |
| ទំហំថាសពេញ | disk | 1 | 1 | 1 |
| ការប្រើប្រាស់ CPU ខ្ពស់ | cpu | 1 | 1 | 1 |
| VPS មិនអាចភ្ជាប់ internet បាន | vps-network | 1 | 2 | 2 |
| SSH timeout នៅលើ VPS | ssh | 1 | 1 | 1 |
| DNS មិនដំណើរការ | dns | 1 | 2 | 1 |

## AskBase hybrid search benchmark v1

24 queries. Index coverage: {'documents': 15, 'indexed_documents': 15, 'document_coverage_pct': 100.0, 'published_set_chunks': 63, 'searchable_chunks': 63, 'chunk_coverage_pct': 100.0}

| method | k | P@k | Recall@k | MRR | nDCG@k | latency mean ms | p50 | p95 |
|---|---|---|---|---|---|---|---|---|
| semantic | 5 | 0.3833 | 0.9792 | 0.941 | 0.9111 | 825.4 | 791.9 | 1097.9 |
| keyword | 5 | 0.3417 | 0.875 | 0.9375 | 0.8914 | 95.6 | 92.7 | 116.3 |
| hybrid | 5 | 0.3833 | 0.9583 | 1.0 | 0.9553 | 931.3 | 878.9 | 1165.7 |
| semantic | 10 | 0.2125 | 1.0 | 0.941 | 0.9161 | 843.7 | 790.8 | 1239.7 |
| keyword | 10 | 0.1917 | 0.9375 | 0.9375 | 0.9043 | 100.5 | 96.4 | 122.6 |
| hybrid | 10 | 0.2125 | 1.0 | 1.0 | 0.9644 | 889.7 | 840.9 | 1103.0 |
| semantic | 20 | 0.1062 | 1.0 | 0.941 | 0.9161 | 859.1 | 861.8 | 1048.1 |
| keyword | 20 | 0.0979 | 0.9583 | 0.9375 | 0.9083 | 96.0 | 89.8 | 125.1 |
| hybrid | 20 | 0.1062 | 1.0 | 1.0 | 0.9644 | 925.3 | 920.7 | 1101.1 |

### MRR by query category (k=10)

| category | queries | semantic | keyword | hybrid |
|---|---|---|---|---|
| exact-cve | 3 | 1.0 | 1.0 | 1.0 |
| exact-error | 3 | 1.0 | 1.0 | 1.0 |
| exact-ip | 1 | 0.25 | 1.0 | 1.0 |
| exact-purl | 1 | 1.0 | 1.0 | 1.0 |
| exact-version | 3 | 1.0 | 1.0 | 1.0 |
| khmer | 4 | 1.0 | 1.0 | 1.0 |
| sbom | 1 | 1.0 | 1.0 | 1.0 |
| synonym | 6 | 1.0 | 0.9167 | 1.0 |
| synonym-cve | 2 | 0.6666 | 0.5 | 1.0 |

### MRR and Recall@10 by language (k=10)

| language | queries | semantic MRR | keyword MRR | hybrid MRR | hybrid R@10 |
|---|---|---|---|---|---|
| en | 20 | 0.9292 | 0.925 | 1.0 | 1.0 |
| km | 2 | 1.0 | 1.0 | 1.0 | 1.0 |
| mixed | 2 | 1.0 | 1.0 | 1.0 | 1.0 |

### Per query, first relevant rank at k=10 (— = none in the top 10)

| query | category | semantic | keyword | hybrid |
|---|---|---|---|---|
| CVE-2021-44228 | exact-cve | 1 | 1 | 1 |
| CVE-2024-3094 | exact-cve | 1 | 1 | 1 |
| CVE-2014-0160 | exact-cve | 1 | 1 | 1 |
| ERROR 2003 (HY000) | exact-error | 1 | 1 | 1 |
| ERROR 1045 | exact-error | 1 | 1 | 1 |
| ERROR 1040 too many connections | exact-error | 1 | 1 | 1 |
| 10.40.8.15 | exact-ip | 4 | 1 | 1 |
| openssl 1.0.1f | exact-version | 1 | 1 | 1 |
| log4j-core 2.14.1 | exact-version | 1 | 1 | 1 |
| pkg:deb/debian/xz-utils@5.6.0 | exact-purl | 1 | 1 | 1 |
| MySQL 8.0.36 upgrade | exact-version | 1 | 1 | 1 |
| MySQL refuses | synonym | 1 | 1 | 1 |
| MySQL refuses connections | synonym | 1 | 1 | 1 |
| Cannot connect to database server | synonym | 1 | 1 | 1 |
| Database connection rejected | synonym | 1 | 2 | 1 |
| the database says it has too many clients | synonym | 1 | 1 | 1 |
| read replica returns stale data | synonym | 1 | 1 | 1 |
| backdoor in a compression library | synonym-cve | 3 | 2 | 1 |
| remote code execution in a Java logging library | synonym-cve | 1 | 2 | 1 |
| which components in the webshop SBOM are vulnerable? | sbom | 1 | 1 | 1 |
| MySQL បដិសេធការតភ្ជាប់ | khmer | 1 | 1 | 1 |
| មិនអាចភ្ជាប់ទៅមូលដ្ឋានទិន្នន័យបានទេ | khmer | 1 | 1 | 1 |
| ការតភ្ជាប់ច្រើនពេក | khmer | 1 | 1 | 1 |
| ពាក្យសម្ងាត់ MySQL មិនត្រឹមត្រូវ | khmer | 1 | 1 | 1 |

## Embedding (local BGE-M3, CPU)

- Query embedding latency: mean 646.1 ms, p50 642.4 ms, p95 755.3 ms (12 single-text requests)
- Batch: 32 passages, 8162 tokens in 27.96 s = 1.14 passages/s, 291.9 tokens/s

## HNSW recall against exact search (top 30)

Settings: m=16, ef_construction=64, ef_search=max(100, k), iterative_scan=relaxed_order. Vectors: 72.

| filter | queries | mean recall | min recall | results HNSW | results exact | HNSW p50 ms | exact p50 ms |
|---|---|---|---|---|---|---|---|
| no filter | 24 | 1.0 | 1.0 | 30 | 30 | 174.0 | 171.7 |
| selective filter (smallest knowledge base) | 24 | 1.0 | 1.0 | 1 | 1 | 29.4 | 27.3 |

The HNSW column forces an index-ordered scan (enable_seqscan=off, enable_sort=off); forced plan uses the HNSW index: True. The exact column disables index scans, so PostgreSQL sorts every visible vector. With default settings the planner uses HNSW for this corpus: False (on small tables a sequential scan is cheaper and exact).

Forced plan:

```
Limit  (cost=366.56..900.73 rows=30 width=24)
  InitPlan 3
    ->  Limit  (cost=0.28..17.86 rows=1 width=18)
          ->  Index Scan using chunk_embeddings_reuse on chunk_embeddings chunk_embeddings_1  (cost=0.28..791.44 rows=45 width=18)
                Index Cond: (org_id = (NULLIF(current_setting('app.org_id'::text, true), ''::text))::uuid)
                Filter: (ANY (document_id = (hashed SubPlan 2).col1))
                SubPlan 2
                  ->  Bitmap Heap Scan on documents d  (cost=8.52..26.78 rows=15 width=16)
                        Recheck Cond: (org_id = (NULLIF(current_setting('app.org_id'::text, true), ''::text))::uuid)
                        Filter: app_document_visible(id, kb_id, classification)
                        ->  Bitmap Index Scan on documents_id_org_id_key  (cost=0.00..8.52 rows=45 width=0)
                              Index Cond: (org_id = (NULLIF(current_setting('app.org_id'::text, true), ''::text))::uuid)
  ->  Index Scan using chunk_embeddings_hnsw_cosine on chunk_embeddings  (cost=348.70..1149.96 rows=45 width=24)
        Order By: (embedding <=> (InitPlan 3).col1)
        Filter: ((org_id = (NULLIF(current_setting('app.org_id'::text, true), ''::text))::uuid) AND (ANY (document_id = (hashed SubPlan 5).col1)))
        SubPlan 5
          ->  Bitmap Heap Scan on documents d_1  (cost=8.52..26.78 rows=15 width=16)
                Recheck Cond: (org_id = (NULLIF(current_setting('app.org_id'::text, true), ''::text))::uuid)
                Filter: app_document_visible(id, kb_id, classification)
                ->  Bitmap Index Scan on documents_id_org_id_key  (cost=0.00..8.52 rows=45 width=0)
                      Index Cond: (org_id = (NULLIF(current_setting('app.org_id'::text, true), ''::text))::uuid)
```

## Storage (measured) and ingestion

| object | bytes |
|---|---|
| database | 21,059,251 |
| chunk_embeddings (table + TOAST + indexes) | 1,466,368 |
| chunk_embeddings HNSW index | 712,704 |
| chunk_revisions (table + TOAST + indexes) | 1,212,416 |
| chunk_revisions FTS GIN index | 180,224 |
| chunk_revisions identifiers GIN index | 24,576 |

Vectors: 72. Estimated raw float32 = 294,912 bytes; pgvector values = 295,488 bytes (estimates; the measured sizes above include row overhead, TOAST, old revisions and indexes).

Published chunks: 72, tokens 7,360.

| job | count | mean s | p95 s |
|---|---|---|---|
| embed | 42 | 3.41 | 12.94 |
| ingest | 42 | 2.89 | 6.81 |

Per-job wall time from recorded job timestamps (worker concurrency and queueing included).

## Container resources during the benchmark

| container | samples | CPU % mean | CPU % peak | RAM MiB mean | RAM MiB peak |
|---|---|---|---|---|---|
| askbase-rag-api-1 | 166 | 8.5 | 90.3 | 519.5 | 549.4 |
| askbase-rag-embedding-1 | 166 | 223.5 | 593.7 | 1576.2 | 1808.4 |
| askbase-rag-postgres-1 | 166 | 27.6 | 107.3 | 121.7 | 150.6 |

docker stats samples taken about every 2 s during the benchmark; 100% = one CPU core.

## Not measured

- Reranked retrieval: NOT_TESTED (no reranker is configured; the feature flag is off).
- BGE-M3 sparse or multi-vector retrieval: NOT_TESTED (not implemented; keyword search is PostgreSQL FTS).
