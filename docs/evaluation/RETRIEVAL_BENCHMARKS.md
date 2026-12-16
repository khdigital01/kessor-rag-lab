# Retrieval benchmarks

This page compares **keyword**, **semantic** and **hybrid** retrieval in KESSOR RAG Lab. Every number
below was measured on 2026-12-13 by `make benchmark`. The run started at 14:45 UTC and took 362.6 s.
The raw output is [tests/evaluation/results/benchmark-latest.md](../../tests/evaluation/results/benchmark-latest.md),
and the per-query data is in `benchmark-latest.json` next to it.

> **Read this first.** Both datasets are small and **synthetic**: 15 documents, 72 searchable
> chunks and 43 queries. The results show how the three methods behave on this lab corpus. They
> are **not** a prediction of quality on real documents. Many cells are at the ceiling (1.0),
> so small differences between methods matter more than the absolute values.

## How to reproduce

```bash
make up && make seed      # loads the synthetic documents and both evaluation datasets
make benchmark            # about 6 minutes on the machine below
```

The benchmark logs in as the seeded `manager.dev` user and runs every query through the real search API
in all three modes, at k = 5, 10 and 20. It also measures:

* HNSW recall against an exact scan;
* query and batch embedding speed;
* database storage and ingestion job times;
* container CPU and RAM, sampled with `docker stats` about every 2 s.

## Environment

| item | value |
|---|---|
| Host CPU | Intel Core i9-9880H @ 2.30 GHz (no GPU used) |
| Docker VM | 16 vCPU, 7.7 GiB RAM, Docker Desktop, kernel 6.12.69-linuxkit |
| Host load average at start | 9.87 / 8.00 / 7.71 |
| Other containers on the same VM | 30 (they compete for CPU, so latency is noisy) |
| API runtime | Python 3.12.16 |
| Embedding model | BAAI/bge-m3, revision `5617a9f61b02`, 1,024 dimensions, CPU |
| Search settings | `SEMANTIC_TOP_K=30`, `KEYWORD_TOP_K=30`, `HYBRID_TOP_K=20`, `RRF_K=60`, `KEYWORD_EXACT_BOOST=1.0`, `HNSW_EF_SEARCH=100` |

## What the metrics mean

| metric | plain meaning |
|---|---|
| **Recall@k** | Share of the relevant chunks that appear in the top k. 1.0 means nothing relevant was missed. |
| **P@k** (precision) | Share of the top k that is relevant. Most queries have only 1–2 relevant chunks, so P@5 cannot go much above 0.4 here. |
| **MRR** | 1 / (rank of the first relevant result), averaged over queries. 1.0 means the first result was always relevant. |
| **nDCG@k** | Rewards relevant results that appear near the top. 1.0 is the ideal order. |
| **latency** | Wall-clock time of one API search call, including query embedding (semantic and hybrid). |

## Dataset 1: KESSOR RAG Lab synthetic retrieval set v1 (19 queries)

Called `AskBase synthetic retrieval set v1` when this benchmark ran; renamed on 2026-12-16.

These are cloud and VPS support questions: 13 in English, 3 in Khmer and 3 mixing Khmer with
English terms.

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

MRR and Recall@10 by language (k = 10):

| language | queries | semantic MRR | keyword MRR | hybrid MRR | hybrid R@10 |
|---|---|---|---|---|---|
| English | 13 | 1.0 | 0.9615 | 1.0 | 1.0 |
| Khmer | 3 | 1.0 | 1.0 | 1.0 | 1.0 |
| mixed Khmer + English | 3 | 1.0 | 0.6667 | 0.8333 | 1.0 |

**Observation:** on this set semantic search alone is best. Hybrid falls below it on one query,
`VPS មិនអាចភ្ជាប់ internet បាន` ("VPS cannot connect to the internet"). A re-run of that query
after the benchmark gave these ranks:

| chunk | semantic rank | keyword rank | RRF score | hybrid rank |
|---|---|---|---|---|
| Khmer guide, SSH section (not relevant) | 3 | 1 | 1/63 + 1/61 = 0.032266 | 1 |
| English runbook, "VPS Internet Connectivity" (relevant) | 2 | 2 | 1/62 + 1/62 = 0.032258 | 2 |
| Khmer guide, internet section (relevant) | 1 | 5 | 1/61 + 1/66 = 0.031778 | 3 |

The SSH section shares the words "VPS … cannot connect" with the question, so keyword search
put it first. It beats the relevant chunk by only 0.000008. RRF uses ranks only, so a chunk
ranked high by one engine and moderately by the other can win. RRF does not always beat the
better of its two inputs.

**Change since the baseline.** Before this work, keyword MRR on this set was 0.9474. It is now
0.9211. The only query that changed is `DNS មិនដំណើរការ` ("DNS is not working"). At baseline,
keyword search ranked the DNS section first; it now comes second. In between, four synthetic lab
documents were added, taking the corpus from 11 to 15 documents and from 46 to 63 chunks. One of
them, the Khmer MySQL guide, contains the exact phrase "មិនដំណើរការ" ("not working"), and keyword
search now ranks it first. The search code did not cause this. A larger corpus means more
accidental Khmer word overlaps, which is the Khmer keyword limitation described below. Semantic
and hybrid search still rank the DNS section first.

## Dataset 2: KESSOR RAG Lab hybrid search benchmark v1 (24 queries)

Called `AskBase hybrid search benchmark v1` when this benchmark ran; renamed on 2026-12-16.

This set was written to test the cases the brief asks for:

* exact CVE IDs, error codes, an IP address, software versions and a package URL (purl);
* synonym questions ("Database connection rejected");
* CVEs described without their ID ("backdoor in a compression library");
* an SBOM question;
* four Khmer questions.

| method | k | P@k | Recall@k | MRR | nDCG@k | latency mean ms | p50 | p95 |
|---|---|---|---|---|---|---|---|---|
| semantic | 5 | 0.3833 | 0.9792 | 0.941 | 0.9111 | 825.4 | 791.9 | 1097.9 |
| keyword | 5 | 0.3417 | 0.875 | 0.9375 | 0.8914 | 95.6 | 92.7 | 116.3 |
| hybrid | 5 | 0.3833 | 0.9583 | 1.0 | 0.9553 | 931.3 | 878.9 | 1165.7 |
| semantic | 10 | 0.2125 | 1.0 | 0.941 | 0.9161 | 843.7 | 790.8 | 1239.7 |
| keyword | 10 | 0.1917 | 0.9375 | 0.9375 | 0.9043 | 100.5 | 96.4 | 122.6 |
| hybrid | 10 | 0.2125 | 1.0 | **1.0** | **0.9644** | 889.7 | 840.9 | 1103.0 |
| semantic | 20 | 0.1062 | 1.0 | 0.941 | 0.9161 | 859.1 | 861.8 | 1048.1 |
| keyword | 20 | 0.0979 | 0.9583 | 0.9375 | 0.9083 | 96.0 | 89.8 | 125.1 |
| hybrid | 20 | 0.1062 | 1.0 | 1.0 | 0.9644 | 925.3 | 920.7 | 1101.1 |

MRR by query category (k = 10):

| category | queries | semantic | keyword | hybrid |
|---|---|---|---|---|
| exact CVE ID | 3 | 1.0 | 1.0 | 1.0 |
| exact error code | 3 | 1.0 | 1.0 | 1.0 |
| exact IP address | 1 | **0.25** | 1.0 | 1.0 |
| exact package URL | 1 | 1.0 | 1.0 | 1.0 |
| exact software version | 3 | 1.0 | 1.0 | 1.0 |
| Khmer | 4 | 1.0 | 1.0 | 1.0 |
| SBOM | 1 | 1.0 | 1.0 | 1.0 |
| synonym | 6 | 1.0 | 0.9167 | 1.0 |
| CVE described without its ID | 2 | 0.6666 | **0.5** | 1.0 |

**Observations:**

* Hybrid is the only method that finds the right chunk first for all 24 queries.
* `10.40.8.15`: semantic search ranks the correct chunk 4th, because an embedding does not
  "know" one IP address from another. Keyword search finds it at rank 1 by exact match, and
  hybrid keeps rank 1.
* `backdoor in a compression library`: semantic ranks the right chunk 3rd and keyword 2nd.
  Because the same chunk appears high in both lists, RRF moves it to rank 1. This is the case
  hybrid search is built for.
* `Database connection rejected` (no shared words with "refuses"): keyword rank 2, semantic and
  hybrid rank 1.

### Effect of the exact-identifier fix

During this work the worker was found running code from before the exact-identifier change. The
5 documents seeded that day were stored with **no** identifiers. After a worker restart and
`make backfill-identifiers`, the benchmark was run again. Same dataset, k = 10:

| method | metric | before fix | after fix |
|---|---|---|---|
| keyword | MRR | 0.9167 | 0.9375 |
| keyword | nDCG@10 | 0.8829 | 0.9043 |
| keyword | `ERROR 1045` first relevant rank | 2 | 1 |
| hybrid | nDCG@10 | 0.9626 | 0.9644 |
| hybrid | P@5 | 0.375 | 0.3833 |

Most exact queries already worked before the fix, because PostgreSQL full-text search also
matches these strings as words. The identifier index helps where full-text search splits a token
badly (for example `ERROR 1045`), and it makes the match visible as `matched identifiers` in the
result.

## Latency

Latency on this machine is dominated by the **query embedding**, which runs BGE-M3 on the CPU.

| step | measured |
|---|---|
| Query embedding (12 single-text calls) | mean 646.1 ms, p50 642.4 ms, p95 755.3 ms |
| Keyword search (whole API call) | 96–125 ms mean across both sets |
| Semantic search (whole API call) | 769–1,077 ms mean |
| Hybrid search (whole API call) | 890–1,190 ms mean |
| Batch embedding | 32 passages, 8,162 tokens in 27.96 s: 1.14 passages/s, 291.9 tokens/s |

Hybrid search runs the keyword and semantic searches one after the other, so it costs about
their sum. The machine was busy: its load average was about 8–10, and 30 other projects'
containers were running. Treat latency as indicative only. In an earlier run on the same day,
hybrid search on dataset 1 at k = 10 averaged 796 ms. In this run it averaged 1,173 ms, with
identical quality numbers.

**Why latency is higher than the baseline.** The baseline evaluation ran at 12:48 UTC, before any
change. It measured mean semantic search at 225 ms and keyword search at 30 ms. The evaluation at
14:38 UTC, measured the same way, gave 845 ms and 85 ms. The evidence points to the machine, not
the code:

* The embedding container is the same container, started at 12:41 UTC, running the same image.
  Its code did not change, yet a single query embedding went from under 200 ms to 650–1,000 ms.
* After the benchmark, the Docker VM had **no free swap** (1 GiB, all used) and about 0.8 GiB
  of memory available out of 7.7 GiB. Linux memory pressure showed all tasks stalled on memory
  5.8 % of the time over 5 minutes.
* KESSOR RAG Lab itself uses about 4.9 GiB of the VM: embedding about 1.1–1.8 GiB, ClamAV about
  0.9 GiB, worker about 0.8 GiB, Keycloak about 0.6 GiB (running although SSO is off), web and API
  about 0.5 GiB each. The other projects' containers share the remaining memory.

A fair latency comparison needs an idle machine with free memory, or a dedicated host. Until
then, compare latency only between runs made at the same time.

## HNSW index recall against exact search (top 30)

Index settings: `m=16`, `ef_construction=64`, `ef_search = max(100, k)`,
`iterative_scan = relaxed_order`. There were 72 vectors and 24 queries.

| filter | mean recall | min recall | HNSW p50 ms | exact p50 ms |
|---|---|---|---|---|
| none | 1.0 | 1.0 | 174.0 | 171.7 |
| smallest knowledge base only | 1.0 | 1.0 | 29.4 | 27.3 |

The HNSW column forces PostgreSQL to use the index. The plan confirms that
`chunk_embeddings_hnsw_cosine` was used, with the permission filter applied in the same query. With
default settings the planner **does not** use HNSW at this size: a sequential scan of 72 vectors
is cheaper and exact. The index only starts to matter with many thousands of chunks. Recall at
that scale is **NOT_TESTED**.

## Storage and ingestion (measured)

| object | bytes |
|---|---|
| whole database | 21,059,251 |
| `chunk_embeddings` (table, TOAST and indexes) | 1,466,368 |
| HNSW index alone | 712,704 |
| `chunk_revisions` (table, TOAST and indexes) | 1,212,416 |
| full-text GIN index | 180,224 |
| identifier GIN index | 24,576 |

72 vectors × 4,096 bytes = 294,912 bytes of raw float32. In pgvector each value takes
4 × 1,024 + 8 bytes, so the vector values take 295,488 bytes. The measured table is about
5 times larger because it also stores row overhead, old revisions and the HNSW index. The 72
published chunks hold 7,360 tokens.

| job type | jobs | mean s | p95 s |
|---|---|---|---|
| embed | 42 | 3.41 | 12.94 |
| ingest | 42 | 2.89 | 6.81 |

Times are from the job records. They include waiting in the queue.

## Container resources during the benchmark

| container | CPU % mean | CPU % peak | RAM MiB mean | RAM MiB peak |
|---|---|---|---|---|
| API | 8.5 | 90.3 | 519.5 | 549.4 |
| embedding (BGE-M3) | 223.5 | 593.7 | 1,576.2 | 1,808.4 |
| PostgreSQL | 27.6 | 107.3 | 121.7 | 150.6 |

166 samples were taken. 100 % means one CPU core. The embedding service is the only heavy
component: about 1.5–1.8 GiB RAM, and several cores while it embeds.

## Not measured

| item | status | why |
|---|---|---|
| Reranked retrieval | NOT_TESTED | No reranker is configured; the feature flag is off. |
| BGE-M3 sparse or multi-vector retrieval | NOT_TESTED | Not implemented. Keyword search is PostgreSQL full-text search, which is a different thing. |
| HNSW recall and latency at large scale (10k+ chunks) | NOT_TESTED | The lab corpus has 72 chunks. |
| GPU embedding | NOT_TESTED | No GPU on the test machine. |
| Answer quality of a generative LLM | NOT_TESTED | No real local or external model was run. Only the mock provider was used in tests. |
| Khmer at realistic volume | NOT_TESTED | Only 5 Khmer and 5 mixed Khmer + English queries exist across both sets. That is too few to be strong evidence. |

## Limitations

* **Khmer keyword search** works on hashed Khmer grapheme-cluster bigrams, because PostgreSQL
  cannot split Khmer text into words. Keyword MRR was 1.0 on the 5 Khmer-only queries, but
  0.6667 on the 3 mixed Khmer + English queries of dataset 1, against 1.0 for semantic search.
  It has not been tested on a larger Khmer corpus.
* `ts_rank_cd` is PostgreSQL's cover-density rank, **not BM25**. Keyword scores are not
  comparable across queries.
* Ceiling effects: with 72 chunks, many methods score 1.0. A larger, harder dataset is needed
  to separate them reliably.

## សេចក្ដីសង្ខេបជាភាសាខ្មែរ

ការវាស់វែងនេះប្រៀបធៀបការស្វែងរកបីប្រភេទ៖ តាមពាក្យគន្លឹះ (keyword) តាមអត្ថន័យ (semantic)
និងរួមបញ្ចូលគ្នា (hybrid)។ នៅលើសំណុំសំណួរ ២៤ ការស្វែងរក hybrid រកឃើញចម្លើយត្រឹមត្រូវនៅលំដាប់ទី ១
គ្រប់សំណួរ (MRR = 1.0)។ ការស្វែងរកតាមអត្ថន័យខ្សោយលើលេខ IP ពិតប្រាកដ ហើយការស្វែងរកតាមពាក្យគន្លឹះ
ខ្សោយលើសំណួរដែលប្រើពាក្យផ្សេងគ្នា។ ទិន្នន័យនេះជាទិន្នន័យសាកល្បងតូច ដូច្នេះលទ្ធផលមិនតំណាងឱ្យឯកសារពិតទេ។
