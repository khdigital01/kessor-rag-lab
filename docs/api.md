# API

Versioned REST API under `/api/v1`, served by `rag-api` behind `rag-proxy`. Interactive
OpenAPI documentation: `http://localhost:18080/api/docs` (schema at `/api/openapi.json`).

## Authentication

| Client | How |
|---|---|
| Browser, local account (default) | `POST /api/v1/auth/local-login` with JSON `{username, password, next}`. On success the API sets an HttpOnly, SameSite=Lax session cookie (`rag_session`); the session lives in Redis (8 h maximum, 1 h idle). |
| Browser, single sign-on (when `AUTH_SSO_ENABLED=true`) | `GET /api/v1/auth/login?next=/path` redirects to the identity provider (authorization code + PKCE); the callback sets the same session cookie. Returns `404 sso_disabled` while SSO is off. |
| API clients | `Authorization: Bearer <access token>` issued by the OIDC provider for audience `rag-api`. |

* `GET /api/v1/auth/config` (public) tells the login page which methods are enabled.
* Local accounts: `POST /api/v1/auth/change-password`. While a temporary password is pending,
  every other endpoint except `/me` and logout returns `403 password_change_required`.
  Changing or resetting a password ends the account's other sessions (`401 session_revoked`).
* Unknown usernames and wrong passwords both return `401 invalid_credentials`; after 5 failures
  for a username, sign-in returns `429 too_many_attempts` for 15 minutes.

* `GET /api/v1/me` returns the user, organization, roles, permissions, clearance and, for
  browser sessions, `csrf_token`.
* Every `POST`, `PUT`, `PATCH` and `DELETE` made with the session cookie must send
  `X-CSRF-Token: <csrf_token>`; otherwise `403 csrf_failed`.
* `POST /api/v1/auth/logout` destroys the server-side session and returns the identity
  provider's `logout_url`.

## Conventions

* **Errors**: `{"error": {"code", "message", "details", "request_id"}}`. Codes include
  `unauthenticated`, `forbidden`, `not_found`, `validation_error`, `rate_limited`,
  `duplicate_document`, `signature_mismatch`, `archive_bomb`, `macro_detected`,
  `classification_above_clearance`, `review_incomplete`, `embeddings_pending`, `model_mismatch`.
* **Request ids**: every response carries `X-Request-ID` (also logged and stored on audit events).
* **Pagination**: `?limit=50&offset=0`, responses `{items, total, limit, offset}`.
* **Idempotency**: send `Idempotency-Key: <uuid>` on uploads, article creation, knowledge base,
  evaluation and connector creation, chunk regeneration and embedding jobs. A replay with the
  same body returns the stored response; the same key with a different body returns `422`.
* **Rate limits** (per user per minute, configurable): search 120, upload 30; sign-in 30 per IP.
* **Authorization**: RBAC permission checks in the API plus PostgreSQL row-level security for
  organization, knowledge base, classification and document ACL. Hidden resources return `404`.
* **Scores**: `vector_similarity` is cosine similarity, `keyword_score` is a full-text rank plus
  exact-token boosts, `hybrid_score` is a Reciprocal Rank Fusion score. None is a probability.

## Main flows

```text
POST /api/v1/knowledge-bases                      create KB (creator gets manage access)
POST /api/v1/documents/upload                     multipart: file, kb_id, title?, classification?
GET  /api/v1/documents/{id}                       status: uploaded → scanning → extracting → extracted → chunking → review_required
GET  /api/v1/documents/{id}/extracted-text        text, pages, sections, blocks
POST /api/v1/documents/{id}/chunk-preview         {config} or {configs: [...]} — never writes
POST /api/v1/documents/{id}/chunk                 regenerate the draft chunk set
GET  /api/v1/documents/{id}/chunks                chunks of the draft (default) or a given set
PATCH /api/v1/chunks/{id}                         edit → new revision
POST /api/v1/chunk-sets/{id}/approve-all
POST /api/v1/chunk-sets/{id}/publish              {embed_if_needed: true} → embedding job, then atomic publish
POST /api/v1/search/hybrid                        {query, kb_ids?, top_k?, ...}
POST /api/v1/search/results/{result_id}/feedback  {relevance: relevant|irrelevant}
POST /api/v1/evaluations/{id}/run                 {methods, k}
```

## Endpoints

Generated from the running service's OpenAPI schema.

| Tag | Method | Path | Summary |
|---|---|---|---|
| administration | GET | `/api/v1/admin/roles` | Roles and their permissions |
| administration | GET | `/api/v1/admin/security` | Security posture |
| administration | GET | `/api/v1/admin/settings` | Organization settings |
| administration | GET | `/api/v1/admin/system` | System information |
| administration | GET | `/api/v1/admin/users` | Organization members |
| administration | PATCH | `/api/v1/admin/users/{user_id}` | Update roles or status (roles managed by the IdP are re-synced at sign-in) |
| administration | POST | `/api/v1/admin/users` | Create a local user account in this organization |
| administration | POST | `/api/v1/admin/users/{user_id}/reset-password` | Reset a local account's password (ends its sessions) |
| administration | PUT | `/api/v1/admin/settings/{key}` | Set an organization setting |
| administration | PUT | `/api/v1/admin/users/{user_id}/clearance` | Change a user's clearance (security officers; never your own) |
| authentication | GET | `/api/v1/auth/config` | Available sign-in methods (public) |
| authentication | GET | `/api/v1/auth/login` | Start single sign-on (when enabled) |
| authentication | GET | `/api/v1/me` | Current user, roles, permissions and clearance |
| authentication | POST | `/api/v1/auth/change-password` | Change your own password (local accounts) |
| authentication | POST | `/api/v1/auth/local-login` | Sign in with a local username and password |
| authentication | POST | `/api/v1/auth/logout` | Sign out |
| chunking | GET | `/api/v1/chunk-sets/{set_id}` | Chunk set details with live review and embedding counts |
| chunking | GET | `/api/v1/chunking/configurations` | Saved chunking configurations |
| chunking | GET | `/api/v1/chunking/strategies` | Available chunking strategies and defaults |
| chunking | GET | `/api/v1/documents/{doc_id}/chunk-sets` | Chunk sets of a document |
| chunking | GET | `/api/v1/documents/{doc_id}/chunks` | Chunks of a chunk set (default: current draft, else published) |
| chunking | POST | `/api/v1/chunk-sets/{set_id}/approve-all` | Approve every pending or edited chunk in the set |
| chunking | POST | `/api/v1/chunk-sets/{set_id}/clone` | Create an editable draft from a chunk set |
| chunking | POST | `/api/v1/chunk-sets/{set_id}/publish` | Publish the chunk set as the searchable version |
| chunking | POST | `/api/v1/chunking/configurations` | Save a chunking configuration |
| chunking | POST | `/api/v1/documents/{doc_id}/chunk` | Regenerate draft chunks (replaces the current draft) |
| chunking | POST | `/api/v1/documents/{doc_id}/chunk-preview` | Preview chunks for one or more configurations |
| chunking | POST | `/api/v1/documents/{doc_id}/embed` | Generate local embeddings for approved chunks |
| chunks | GET | `/api/v1/chunks/{chunk_id}` | Chunk details with current and published revisions |
| chunks | GET | `/api/v1/chunks/{chunk_id}/revisions` | Revision history of a chunk |
| chunks | PATCH | `/api/v1/chunks/{chunk_id}` | Edit chunk content (creates a new revision) |
| chunks | POST | `/api/v1/chunks/bulk` | Approve, exclude or restore many chunks |
| chunks | POST | `/api/v1/chunks/merge` | Merge adjacent draft chunks |
| chunks | POST | `/api/v1/chunks/{chunk_id}/approve` | Approve a chunk |
| chunks | POST | `/api/v1/chunks/{chunk_id}/embed` | Embed this chunk's approved current revision |
| chunks | POST | `/api/v1/chunks/{chunk_id}/exclude` | Exclude a chunk (removed from search immediately) |
| chunks | POST | `/api/v1/chunks/{chunk_id}/restore` | Restore an excluded chunk (needs approval again) |
| chunks | POST | `/api/v1/chunks/{chunk_id}/split` | Split a draft chunk into two |
| documents | DELETE | `/api/v1/documents/{doc_id}` | Delete a document (removed from search immediately) |
| documents | GET | `/api/v1/documents` | List documents |
| documents | GET | `/api/v1/documents/{doc_id}` | Document details (deleted documents: 404 unless include_deleted by auditors/managers) |
| documents | GET | `/api/v1/documents/{doc_id}/events` | Processing log (no document content) |
| documents | GET | `/api/v1/documents/{doc_id}/extracted-text` | Extracted text with pages, sections and blocks |
| documents | GET | `/api/v1/documents/{doc_id}/original` | Download or view the original file |
| documents | GET | `/api/v1/documents/{doc_id}/versions` | Document versions |
| documents | PATCH | `/api/v1/documents/{doc_id}` | Update title or classification |
| documents | POST | `/api/v1/documents/articles` | Create a manual knowledge article (Markdown) |
| documents | POST | `/api/v1/documents/upload` | Upload a document (validated, malware-scanned, then processed) |
| documents | POST | `/api/v1/documents/{doc_id}/extract` | Re-run extraction for the latest version |
| documents | POST | `/api/v1/documents/{doc_id}/versions` | Upload a new version of a document |
| documents | PUT | `/api/v1/documents/{doc_id}/acl` | Replace the document access-control list |
| evaluation | GET | `/api/v1/evaluations` | Evaluation datasets |
| evaluation | GET | `/api/v1/evaluations/runs/{run_id}` | Evaluation run with per-query metrics |
| evaluation | GET | `/api/v1/evaluations/{dataset_id}` | Dataset with queries, judgments and runs |
| evaluation | POST | `/api/v1/evaluations` | Create an evaluation dataset with queries and judgments |
| evaluation | POST | `/api/v1/evaluations/{dataset_id}/queries` | Add a query to a dataset |
| evaluation | POST | `/api/v1/evaluations/{dataset_id}/run` | Run the dataset against one or more retrieval methods |
| knowledge bases | DELETE | `/api/v1/knowledge-bases/{kb_id}` | Delete a knowledge base (documents are removed from search) |
| knowledge bases | GET | `/api/v1/knowledge-bases` | List knowledge bases visible to the caller |
| knowledge bases | GET | `/api/v1/knowledge-bases/{kb_id}` | Knowledge base details, grants and statistics |
| knowledge bases | PATCH | `/api/v1/knowledge-bases/{kb_id}` | Update a knowledge base |
| knowledge bases | POST | `/api/v1/knowledge-bases` | Create a knowledge base |
| knowledge bases | PUT | `/api/v1/knowledge-bases/{kb_id}/permissions` | Replace knowledge base access grants |
| operations | GET | `/api/v1/connectors` | Connectors |
| operations | GET | `/api/v1/connectors/{connector_id}/runs` | Sync history |
| operations | GET | `/api/v1/embedding-jobs` | Embedding jobs |
| operations | GET | `/api/v1/embedding-models` | Registered embedding models and service status |
| operations | GET | `/api/v1/jobs` | Processing jobs |
| operations | GET | `/api/v1/jobs/{job_id}` | Job details and log |
| operations | POST | `/api/v1/connectors` | Create a connector |
| operations | POST | `/api/v1/connectors/{connector_id}/sync` | Start a sync |
| operations | POST | `/api/v1/jobs/{job_id}/cancel` | Cancel a queued or running job |
| operations | POST | `/api/v1/jobs/{job_id}/retry` | Retry a failed or cancelled job |
| search | GET | `/api/v1/search/runs` | Recent search test runs |
| search | GET | `/api/v1/search/runs/{run_id}` | A recorded search run with its results and feedback |
| search | GET | `/api/v1/search/runs/{run_id}/export` | Export a search run (only results you can still access) |
| search | POST | `/api/v1/search/compare` | Compare retrieval methods and chunking variants side by side |
| search | POST | `/api/v1/search/context-preview` | Preview the context package a future LLM would receive (not sent anywhere) |
| search | POST | `/api/v1/search/hybrid` | Hybrid search (Reciprocal Rank Fusion of vector and keyword rankings) |
| search | POST | `/api/v1/search/keyword` | Keyword search (PostgreSQL full text + exact technical tokens + Khmer n-grams) |
| search | POST | `/api/v1/search/results/{result_id}/feedback` | Mark a search result relevant or irrelevant |
| search | POST | `/api/v1/search/runs/{run_id}/save-query` | Save the query and its feedback as an evaluation query |
| search | POST | `/api/v1/search/vector` | Vector search (local BGE-M3 query embedding + pgvector cosine) |
| system | GET | `/api/v1/audit-events` | Audit events |
| system | GET | `/api/v1/health` | Service health (details for signed-in users) |
| system | GET | `/api/v1/stats` | Dashboard metrics (scoped to what the caller may see) |
