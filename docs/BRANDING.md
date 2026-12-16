# Branding

On 2026-12-15 the project was renamed from **AskBase** to **KESSOR RAG Lab**. Only names that
people see were changed. Internal identifiers that existing data depends on keep the old name.
They are listed below with the reason each one stays.

## Identity

| Item | Value |
|---|---|
| Application name | KESSOR RAG Lab |
| Full project name | KESSOR RAG Practical Lab Kit |
| Edition | Education Edition |
| Repository name | `kessor-rag-lab` |
| Website | https://kessor.net |
| Tagline | Learn. Build. Secure. Share. |
| Slogan | Build Your Own AI. Own Your Data. |
| Footer | KESSOR.NET · Independent Technology & Knowledge Sharing |

GitHub repository description:

> A Docker-based educational RAG lab for hands-on learning in tokenization, chunking, BGE-M3
> embeddings, pgvector, hybrid search, LLM integration, data masking, AI orchestration and
> cybersecurity.

Suggested GitHub topics: `rag`, `retrieval-augmented-generation`, `bge-m3`, `pgvector`,
`hybrid-search`, `education`, `docker`, `self-hosted`, `cybersecurity`, `sbom`.

## Logo and colors

| File | Use |
|---|---|
| [`docs/assets/kessor-rag-lab-logo.svg`](assets/kessor-rag-lab-logo.svg) | logo with name and tagline, for light backgrounds |
| [`docs/assets/kessor-rag-lab-logo-dark.svg`](assets/kessor-rag-lab-logo-dark.svg) | the same for dark backgrounds |
| `apps/web/public/favicon.svg` | browser icon (logo mark only) |
| `apps/web/src/components/brand.tsx` | logo mark, names and footer used by the web app |

The mark is a "K" whose two arms end in vector nodes: documents become vectors, and vectors
lead to answers.

| Color | Hex | Used for |
|---|---|---|
| Navy | `#102B49` | header bar, logo tile |
| Blue | `#2563EB` | primary color in the light theme, logo nodes |
| Light blue | `#91CEFF` | primary color in the dark theme, logo arms, "Education Edition" |
| White | `#FFFFFF` | text on navy, logo stem |

The dark theme uses a darker navy (`#0B1F36`) for the header, so it stands out from the dark
page background.

## What changed

* **Web app:**
  * The header, login page, browser titles, favicon, loading screen, 404 page and a new error
    page now use the new name.
  * A KESSOR.NET footer appears on every page.
  * `/` is now a welcome page with six lab tiles. It used to redirect to `/dashboard`.
  * "Ask" is now labelled "Ask RAG", and the menu has an "API Docs" link.
* **API docs:** the title and description on `/api/docs` and of the embedding service.
* **Docs and settings:** the README, the docs, the comments in `.env.example`, the Makefile and
  the Compose files, and the sign-in realm display names (applied on a fresh install).
* **Tools:** the Grafana dashboard title, the dev certificate organization, the connector and
  model-download User-Agent strings, and the CI artifact name.

Routes, API endpoints, ports (`127.0.0.1:18080` and `127.0.0.1:18443`), sign-in, environment
variable names and data are unchanged.

### Stored names renamed on 2026-12-16

These were visible in the app and are now renamed in the database and in the code that creates or
looks them up (nothing was deleted):

* the default chunking configuration: `KESSOR RAG Lab default (heading-aware recursive 500/80)`;
* the evaluation datasets: `KESSOR RAG Lab synthetic retrieval set v1` and
  `KESSOR RAG Lab hybrid search benchmark v1`;
* the synthetic user emails: `*@kessor-rag-lab.test`;
* the synthetic SBOM fixture text (uploaded as version 2 of the same document).

`tests/evaluation/results/benchmark-latest.json` keeps the old dataset names because it records a
run made before the rename.

## Legacy identifiers that keep the name AskBase

| Identifier | Where | Why it stays | What a rename would take |
|---|---|---|---|
| Docker Compose project `askbase` | `compose.yml` (`name:`), `.env` (`COMPOSE_PROJECT_NAME`) | Docker names containers (`askbase-rag-*`), networks and volumes (`askbase_postgres_data`, `askbase_storage_data`, `askbase_model_cache`, …) after the project. A new name creates new, **empty** volumes, so the database, documents, embeddings and downloaded model would seem to disappear. | Back up, copy every volume to the new name, switch the name, verify, then delete the old volumes. |
| Image names `askbase/*` | `compose.yml`, `compose.dev.yml`, Makefile (`SBOM_IMAGES`), CI workflow | No data depends on them, but SBOM and scan file names and the CI gate use them. | Rebuild every image under the new name and update the Makefile and CI. Low risk; deferred. |
| Sign-in realm `askbase` and issuer `…/auth/realms/askbase` | `OIDC_ISSUER` defaults, realm files `infra/keycloak/askbase-realm*.json`, tests, seed script | The realm name is stored in Keycloak's database and in every issued token. | Import a renamed realm, change the issuer settings, sign everyone in again. |
| Storage bucket `askbase-documents` | `.env` (`RAG_S3_BUCKET`), `packages/shared/config.py` | Every uploaded original is stored in this bucket. | Copy all objects to a new bucket and switch the setting. |
| npm package names `askbase-web`, `askbase-e2e` | `apps/web/package.json`, `tests/e2e/package.json` and their lock files | Private packages, never published. Renaming changes the lock files and forces a reinstall inside the images. (Their descriptions now say KESSOR RAG Lab.) | Rename with the next dependency update. |
| Celery application name `askbase` | `packages/shared/celery_client.py` | Internal task namespace, never shown. | None needed. |
| Grafana dashboard UID `askbase-overview`, provider `askbase` | `infra/monitoring/grafana/` | Bookmarks and links use the UID. The visible title was changed. | Change the UID and update the bookmarks. |
| Migration `0001` header comment, PostgreSQL init log line | `infra/migrations/sql/0001_schema.sql`, `infra/postgres/init/` | Historical files that run once. | None needed. |
| `askbase12345` in the weak-password list | `packages/security/passwords.py` | Still a guessable password, so it stays blocked. `kessor123456`, `kessorraglab` and `kessorrag1234` were added. | — |
| Historical documents | `docs/audit/*`, `DEVELOPMENT_STATUS.md`, `tests/evaluation/results/*` | They describe work done under the old name. | — |
