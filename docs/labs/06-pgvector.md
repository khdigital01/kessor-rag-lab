# Lab 06: pgvector and HNSW

**Goal:** see where vectors live and how the index is used.

## Steps (operator shell)

```bash
docker compose exec rag-postgres psql -U postgres -d rag
```

```sql
-- the column and the index
SELECT format_type(atttypid, atttypmod) FROM pg_attribute
 WHERE attrelid = 'chunk_embeddings'::regclass AND attname = 'embedding';      -- vector(1024)
SELECT indexdef FROM pg_indexes WHERE indexname = 'chunk_embeddings_hnsw_cosine';
-- sizes
SELECT pg_size_pretty(pg_total_relation_size('chunk_embeddings')) AS table_total,
       pg_size_pretty(pg_relation_size('chunk_embeddings_hnsw_cosine')) AS hnsw;
```

The `postgres` superuser bypasses row-level security; use it only for these inspection exercises.
The application connects as `rag_app`, which sees only authorized rows.

## What to observe

* HNSW with `m=16, ef_construction=64, vector_cosine_ops`.
* With a few dozen vectors, PostgreSQL may choose an exact scan instead of the HNSW index: for
  small tables that is faster and exact. The benchmark forces the HNSW plan to compare recall with
  an exact scan (recall 1.0 on this dataset, with and without a selective filter).
* Filtered searches use `hnsw.iterative_scan = relaxed_order` so row-level security and filters do
  not cut results short.

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

pgvector រក្សាទុកវ៉ិចទ័រនៅក្នុង PostgreSQL។ HNSW គឺជាសន្ទស្សន៍ដែលស្វែងរកវ៉ិចទ័រជិតគ្នាបានលឿន។
នៅពេលទិន្នន័យតិច PostgreSQL អាចជ្រើសការស្វែងរកពេញលេញ (exact) ដែលលឿនជាង។
