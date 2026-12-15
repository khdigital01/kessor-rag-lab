# Lab 07: Keyword search and exact identifiers

**Goal:** see what lexical search is good at, and where it fails.

## Steps

1. Search Lab → **Keyword**. Try each query and look at `keyword score`, `matched identifiers`
   and the rank:
   * `ERROR 2003` → MySQL runbook section 1 (exact error code)
   * `10.40.8.15` → security advisory notes (exact IP; `10.40.8.1` would **not** match it)
   * `CVE-2021-44228` → advisory notes (exact CVE)
   * `pkg:maven/org.apache.logging.log4j/log4j-core@2.14.1` → SBOM and advisory (exact purl)
2. Try `database connection rejected`: keyword search finds chunks that share words, not meaning.
3. Try a Khmer query such as `ការតភ្ជាប់ MySQL`: PostgreSQL does not segment Khmer words; KESSOR RAG Lab
   matches Khmer grapheme bigrams as a fallback, which is weaker than semantic search.

## How the score is built

`keyword_score = ts_rank_cd(search_tsv, query, 32) + 1.0 × (exact identifiers matched)`.
`ts_rank_cd` is PostgreSQL's cover-density ranking. **It is not BM25**, and it is not a
probability. Exact identifiers (CVE, GHSA, CWE, IPv4/IPv6/CIDR, domains, MD5/SHA hashes,
versions, package names/purls, error codes) are stored per chunk and compared by equality.

## Default

`KEYWORD_TOP_K=30` candidates.

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

ការស្វែងរកតាមពាក្យគន្លឹះ រកឃើញពាក្យដូចគ្នាពិតប្រាកដ ដូចជា CVE, IP, លេខកំហុស។ វាមិនយល់អត្ថន័យ
ទេ ហើយ PostgreSQL មិនអាចបំបែកពាក្យខ្មែរបានទេ។
