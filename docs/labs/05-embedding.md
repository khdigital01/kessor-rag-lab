# Lab 05: Embeddings and cosine similarity

**Goal:** see what an embedding is and measure similarity between sentences.

## Steps

1. Learning Lab → **Embedding Inspector**. Text A: `MySQL refuses connections.`
2. Look at the vector facts: 1 024 dimensions, float32, L2 norm 1.0, the first values
   (`-0.024182, 0.045418, -0.029152, 0.023064`), input tokens (8 incl. special tokens), time.
3. Add text B and compare. Measured on this deployment:

| Text B | cosine similarity |
|---|---|
| `Database connection rejected.` | 0.8333 |
| `Cannot connect to database server.` | 0.7445 |
| `MySQL បដិសេធការតភ្ជាប់` (Khmer) | 0.9410 |
| `How do I bake bread?` | 0.3438 |

   Different words, same meaning → high similarity; unrelated → low. Cross-language works because
   BGE-M3 is multilingual, but measure it on your own data (Lab 08).

## Storage

Raw float32 vector = 1 024 × 4 = **4 096 bytes**; pgvector value = 4 × 1 024 + 8 = **4 104 bytes**.
Real table, TOAST and HNSW index sizes are larger and are measured on the dashboard (administrators)
and in the benchmark report.

## Rules

* Query and document vectors must come from the same model revision; a mismatch returns
  `409 model_mismatch`. Changing the model means re-embedding.
* Similarity = 1 − cosine distance (pgvector's `<=>` returns distance).

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

Embedding គឺជាលេខ ១០២៤ ដែលតំណាងអត្ថន័យនៃអត្ថបទ។ ប្រយោគដែលមានអត្ថន័យដូចគ្នា មានភាពស្រដៀង
cosine ខ្ពស់ ទោះប្រើពាក្យខុសគ្នា ឬភាសាខុសគ្នាក៏ដោយ។
