# Security

Scope: by default KESSOR RAG Lab processes knowledge entirely inside the deployment environment.
No document content leaves the deployment: no external AI APIs, no hosted inference, no hosted
tracing (LangSmith tracing is force-disabled), no telemetry with document content. The optional
Phase 2 answer step is governed by the LLM security gateway
([architecture/LLM_GATEWAY.md](architecture/LLM_GATEWAY.md)); external models are disabled unless
an administrator enables them, and then only for `public` content. Threat model:
[security/THREAT_MODEL.md](security/THREAT_MODEL.md). Supply chain: [../security/README.md](../security/README.md).

## Controls

| Area | Control | Verified by |
|---|---|---|
| Authentication: local accounts (default) | Username and password stored as PBKDF2-HMAC-SHA256 (600,000 iterations, 16-byte salt, constant-time comparison, automatic rehash). Same error for unknown users and wrong passwords (a dummy hash is checked for unknown names). Lockout after 5 failures per username for 15 minutes plus a per-IP limit. JSON-only login endpoint (no cross-site form posts). Temporary passwords force a change before any other API use. Changing or resetting a password ends every other session of the account. Password policy: at least 12 characters, blocklist of common passwords, must not contain the username. | `tests/security/test_local_accounts.py` (13 tests), `tests/unit/test_passwords.py` |
| Authentication: single sign-on (feature flag) | OIDC (Keycloak in development; company SSO when available) with authorization code + PKCE; tokens validated against the provider's JWKS (issuer, audience `rag-api`, expiry, authorized party). Off by default (`AUTH_SSO_ENABLED`); verified working when switched on. | `test_browser_session_requires_csrf_token`, `test_forged_token_rejected`, `test_unauthenticated_requests_rejected` |
| Sessions | Opaque random id in an HttpOnly, SameSite=Lax cookie (Secure over HTTPS); server-side record keyed by SHA-256 in Redis; 8 h absolute, 1 h idle; logout destroys it | `test_browser_session_requires_csrf_token` |
| CSRF | `X-CSRF-Token` required on unsafe methods with cookie authentication | same test |
| Open redirect | `next` after sign-in must be a same-site relative path | `test_open_redirect_blocked` |
| RBAC | 15 permissions across 10 roles, checked on every endpoint; denials are audited | `test_rbac_read_only_user`, `test_denied_actions_are_audited` |
| Clearance | Documents are `public`/`internal`/`confidential`/`restricted`; users see documents up to their clearance. **A Platform Administrator gets no implicit clearance.** Clearance changes need a Security Engineer or Platform Administrator, never for oneself, never above one's own, always with a reason (audited). | `test_platform_admin_without_clearance_cannot_read_confidential` |
| Document ACLs | Optional per-document user/role ACL; mandatory for `restricted`. Changes apply on the next query (no cache). | `test_document_acl_and_immediate_revocation` |
| Organization isolation | `org_id` on every tenant table, composite foreign keys, PostgreSQL RLS for both runtime roles; no context means no rows | `test_cross_organization_isolation`, `test_database_rls_*` |
| Least-privilege DB roles | separate migration and runtime roles; no runtime role has `SUPERUSER` or `BYPASSRLS`; audit log is append-only for runtime roles | `test_runtime_roles_cannot_bypass_rls`, `test_audit_log_is_append_only` |
| Upload validation | extension allow-list, magic-byte check (extension and content must agree), size limit (25 MB default), UTF-8/UTF-16 text only, JSON must parse, Office files: zip-bomb limits (entries, total size, ratio), path traversal, encryption and macro (`vbaProject.bin`) rejection; `.zip` uploads are not accepted | `test_disguised_and_dangerous_files_rejected`, unit tests |
| Malware scanning | every upload and connector item is scanned by local ClamAV (INSTREAM) **before** parsing; infected files move to `quarantined/` and are never parsed or downloadable; scanning fails closed (retried, then failed) | `test_malware_is_quarantined_and_never_parsed` (EICAR) |
| Sandboxed parsing | parsers run in a child process with address-space, CPU-time, file-size, open-file and core limits, a scrubbed environment (no DB/S3/broker credentials) and a wall-clock timeout, inside a non-root, read-only-rootfs container with all capabilities dropped and `no-new-privileges` | design + `test_ocr_scanned_pdf` |
| Untrusted content | HTML scripts, iframes, forms, navigation and ads are removed, never executed; spreadsheet formulas are read as cached values and never evaluated; CSV exports neutralize formula prefixes; originals other than PDF are served as attachments with `Content-Security-Policy: sandbox` | `test_html_scripts_are_stripped_not_executed`, `test_original_download_*` |
| Sensitive content | private keys, cloud keys, password assignments, tokens, JWTs, emails, Cambodian phone numbers, public IPs and Luhn-valid card numbers are flagged per document and per chunk (types and counts only) | unit tests |
| Stale embeddings | vectors are keyed by revision and checksum; search requires both to match | `test_stale_embedding_is_never_served`, integration tests |
| Deletion | vectors deleted and published revisions cleared immediately; objects, extracted text and chunks purged after `DOCUMENT_PURGE_AFTER_DAYS` (0 in development) | `test_deleted_document_is_not_retrievable` |
| SSRF | connectors: http/https only, no credentials in URLs, ports 80/443, host allow-list, every resolved and connected address must be public (loopback, private, link-local/metadata, multicast, reserved blocked), redirects re-validated, size cap | `test_connectors_block_ssrf`, unit tests |
| Offline inference | `rag-embedding` sits on an internal network only, `HF_HUB_OFFLINE=1`, loads verified safetensors from a read-only volume | `scripts/security/check_offline_embedding.py` (`make test-security`) |
| Model supply chain | pinned revision; SHA-256 (LFS) and git blob hashes verified for every file; pickle weights converted to safetensors once; weights hash re-verified at every start | `scripts/models/prepare_model.py` |
| Secrets | `.env` for development only (random values from `make env`); production uses Docker secrets (`*_FILE`); connector secrets are references to mounted secret files, never stored in the database | `compose.prod.yml` |
| Transport | TLS listener in the proxy (HSTS in production, HTTP redirects to HTTPS); internal services have no published ports | `compose.yml` |
| Rate limiting | per user for search and upload, per IP for sign-in; NGINX request limits | |
| Logging | structured JSON; no document text, chunk text or search query in logs or audit details; NGINX logs paths without query strings | |
| Audit | sign-in, uploads, downloads, deletion, ACL and permission changes, chunk edits/approvals, publishing, embedding, exports, clearance changes, denied requests | `/admin/audit` |

## Production egress policy (enforce at the host firewall)

Docker networks limit which containers can talk to each other; they do not guarantee data
sovereignty. On the production host allow only:

| Source | Destination | Why |
|---|---|---|
| rag-model-init (one-shot, during upgrades) | huggingface.co:443 | pinned, hashed model files — or pre-load the model volume from an internal mirror and block entirely |
| rag-clamav | database.clamav.net:443 | signature updates — or point freshclam at an internal mirror |
| rag-worker | the hosts on `CONNECTOR_ALLOWED_HOSTS`, external S3 | approved connectors only |
| rag-api | company SSO | token exchange and JWKS |
| everything else | deny | |

## Known limitations

* The parser sandbox is a resource-limited subprocess inside the worker container. For hostile
  input at scale, move parsing into a dedicated container with `network_mode: none` (or gVisor)
  that receives files through a shared volume.
* Keycloak 26 marks login cookies `Secure`. Browsers accept them on `http://localhost`, but any
  other development hostname must use HTTPS (the proxy also listens on `127.0.0.1:18443`).
* Sensitive-content detection is pattern-based and flags; it does not redact.
* The development realm and the development local accounts use synthetic users with a shared
  generated password, and the realm has a direct-grant test client (`rag-cli`). Production has
  neither (only the bootstrap administrator, who must change the password).
* Local accounts have no multi-factor authentication yet; use company SSO (with its MFA) when it
  becomes available, or put the application behind the company VPN.
* A user who signs in both locally and through SSO gets two separate accounts (no automatic
  linking by email, which would be unsafe).
* ClamAV needs signature updates; without egress, configure an internal mirror.
