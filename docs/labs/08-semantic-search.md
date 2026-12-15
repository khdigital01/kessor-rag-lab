# Lab 08: Semantic search

**Goal:** find chunks by meaning, across wording and languages.

## Steps

1. Search Lab → **Semantic**. Query `MySQL refuses`. The runbook section *1. MySQL Connection
   Refused* is at rank 1 (measured cosine similarity ≈ 0.74 for "MySQL ERROR 2003 refuses connection").
2. Synonyms: `Cannot connect to database server`, `Database connection rejected`: the same
   section should stay near the top even though the words differ.
3. Cross-language: ask in Khmer (`MySQL បដិសេធការតភ្ជាប់`) and see English and Khmer sections.
4. Compare with Keyword for `10.40.8.15`: semantic search ranked the right chunk only **4th**
   (numbers carry little meaning), keyword search ranked it 1st.

## How it works

The question is embedded locally (BGE-M3), then
`ORDER BY embedding <=> query_vector` (cosine distance) on the HNSW index, inside the same SQL that
applies row-level security. `similarity = 1 − distance`. Default `SEMANTIC_TOP_K=30`.

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

ការស្វែងរកតាមអត្ថន័យ ប្រៀបធៀបវ៉ិចទ័រនៃសំណួរ និងវ៉ិចទ័រនៃ chunk។ វារកឃើញប្រយោគដែលមានអត្ថន័យ
ដូចគ្នា ទោះប្រើពាក្យខុសគ្នា ប៉ុន្តែមិនល្អសម្រាប់លេខ IP ឬលេខកូដពិតប្រាកដទេ។
