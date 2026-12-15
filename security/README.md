# Supply-chain security and release gate

```text
security/
  sbom/                     SBOMs per release: *.syft.json, *.cdx.json (CycloneDX), *.spdx.json (SPDX)
  vulnerability-reports/    *.grype.json, gitleaks-*.json, semgrep.json, SUMMARY.md
  policies/                 vulnerability-exceptions.json, release-gate.md, incident-response.md
  threat-model/             pointer to docs/security/THREAT_MODEL.md
  model-inventory.json      model name, revision, source, license, checksums, tokenizer, runtime
```

Generated reports (`sbom/`, `vulnerability-reports/`) are build outputs: regenerate them for every
release rather than editing them.

## Commands (all tools run in pinned containers)

| Command | Tool | Output |
|---|---|---|
| `make release-build` | docker compose | release images from freshly pulled bases, no cache |
| `make sbom` | Syft v1.57.2 | source tree + 4 release images → syft JSON, CycloneDX, SPDX; model inventory |
| `make vuln-scan` | Grype v0.122.1 | each SBOM → `*.grype.json` (DB cached in volume `askbase_grype_db`) |
| `make secrets-scan` | Gitleaks v8.30.1 | git history + working tree, values redacted |
| `make sast` | Semgrep 1.189.0 (`p/python`, `p/typescript`, `p/dockerfile`, `--metrics=off`) | `semgrep.json` |
| `make security-report` | `scripts/security/summarize_scans.py` | `SUMMARY.md` |
| `make release-gate` | all of the above + lint, unit, web, integration, security tests | exit 1 on a blocking finding |

Network use: image pulls, the Grype vulnerability database and the Semgrep registry rules are
downloaded. Source code, documents and credentials are never uploaded; Semgrep runs with metrics off.

## Release gate rules

See [policies/release-gate.md](policies/release-gate.md). In short, the gate fails on: any secret;
an unexcepted Semgrep `ERROR`; an unexcepted **Critical** vulnerability that has a fix. High and
lower findings, and vulnerabilities without a fix (`wont-fix`, `not-fixed`), are reported, not blocking.
Exceptions need an ID, scope, justification, owner and expiry date
([policies/vulnerability-exceptions.json](policies/vulnerability-exceptions.json)) and stop applying
when they expire.

CI: [.github/workflows/release-gate.yml](../.github/workflows/release-gate.yml) runs the same targets.
**Status: NOT_TESTED in CI** (no remote repository yet); every target was run locally.

## Model inventory

`security/model-inventory.json` is produced inside `rag-embedding` by
`scripts/security/model_inventory.py`: BAAI/bge-m3, revision
`5617a9f61b028005a4858fdac845db406aefb181`, MIT license, safetensors weights with SHA-256, tokenizer
files matching the pinned manifest, download date, and runtime library versions. Model code is never
executed remotely (`trust_remote_code` is not used); weights were converted from pickle to safetensors
once, during preparation.

## Licensing

No project license has been assigned. Before a public release, the owner must choose one and review
third-party licenses (the SBOMs list package licenses; BGE-M3 is MIT).
