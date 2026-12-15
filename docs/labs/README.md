# KESSOR RAG Lab: practical labs

Hands-on exercises that follow one question, **"MySQL refuses"**, from a PDF to a cited answer.
Every number shown in the UI comes from the running system: the real BGE-M3 tokenizer and model,
real PostgreSQL scores and ranks. Synthetic demonstration values are always labelled as such.

Prerequisites: `make init` (or `make up && make seed`), sign in at http://localhost:18080 as
`manager.dev` (password: `RAG_DEV_USER_PASSWORD` in `.env`). The seed loads synthetic documents,
including `tests/fixtures/documents/mysql-troubleshooting.pdf`, a Khmer MySQL guide, security
advisories, an SBOM and a prompt-injection sample.

| Lab | Topic | Where |
|---|---|---|
| [01](01-pdf-extraction.md) | PDF extraction | Documents → a document → Extracted text |
| [02](02-tokenizer.md) | Tokenizer, vocabulary, token IDs and scores | Learning Lab → Tokenizer Inspector |
| [03](03-token-counting.md) | Token counting | Learning Lab, Chunking Studio |
| [04](04-chunking.md) | Chunking and overlap | Chunking Studio |
| [05](05-embedding.md) | Embeddings and cosine similarity | Learning Lab → Embedding Inspector |
| [06](06-pgvector.md) | pgvector and HNSW | psql |
| [07](07-keyword-search.md) | Keyword search and exact identifiers | Search Lab → Keyword |
| [08](08-semantic-search.md) | Semantic search | Search Lab → Semantic |
| [09](09-hybrid-search.md) | Hybrid search and RRF | Search Lab → Hybrid, Learning Lab → RRF calculator |
| [10](10-context-builder.md) | Context builder | Ask → Prompt preview |
| [11](11-llm-integration.md) | Local and external LLMs | Ask |
| [12](12-security.md) | Security gateway, tenant isolation, prompt injection | Ask, Security page |
| [13](13-sbom.md) | SBOM and supply chain | `make sbom`, `security/` |

Khmer: each lab ends with a short Khmer explanation (សេចក្ដីពន្យល់ជាភាសាខ្មែរ).
