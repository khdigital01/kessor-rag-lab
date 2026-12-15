# Release gate policy

A release (a `v*` tag) may be published only when `make release-gate` passes on the release images.

| Check | Blocking when | Tool |
|---|---|---|
| Lint | any ruff error | ruff |
| Unit tests | any failure | pytest, vitest |
| Integration and security tests | any failure (stack running and seeded) | pytest |
| SBOM generation | SBOM missing for the source tree or a release image | Syft |
| Dependency and container vulnerabilities | Critical severity **with a fix available** and no active exception | Grype |
| Secrets | any finding (never excepted) | Gitleaks |
| Static analysis | Semgrep `ERROR` without an active exception | Semgrep |

Reported but not blocking: High/Medium/Low findings, findings without a fix, Semgrep `WARNING`/`INFO`.
Review them at every release; fix High findings with a fix in the next release.

## Exceptions

`vulnerability-exceptions.json` entries need `id`, `kind` (`vulnerability` | `sast`), `scope`
(SBOM target, file path, or `*`), `justification`, `owner` and `expires` (≤ 6 months). Expired
exceptions stop applying automatically. Secrets cannot be excepted: rotate the secret and remove it
from history instead.

## Current exceptions (2026-12-13)

| Rule | Scope | Why | Expires |
|---|---|---|---|
| `avoid-sqlalchemy-text` | `packages/retrieval/search.py` | f-strings splice only constant SQL fragments; all user values are bound parameters | 2027-06-13 |
| `avoid-sqlalchemy-text` | `apps/api/app/routers/evaluations.py` | constant clause; KB IDs bound as `uuid[]` | 2027-06-13 |

## Triage notes for non-blocking findings (2026-12-13)

| Finding | Assessment |
|---|---|
| `dockerfile-pip-extra-index-url` (`apps/embedding/Dockerfile`) | torch CPU wheels come from download.pytorch.org with PyPI as extra index; versions are pinned with constraints. Residual dependency-confusion risk is low; a hash-pinned requirements file would remove it (roadmap). |
| `insufficient-ec-key-size` (`scripts/init/gen_dev_cert.py`) | development-only self-signed certificate on P-256; production uses real certificates. |
| `insecure-hash-algorithm-sha1` (`scripts/models/prepare_model.py`) | SHA-1 is used only to compare Git blob IDs published by Hugging Face for small files; large files are verified with SHA-256. |
