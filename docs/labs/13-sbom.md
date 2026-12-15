# Lab 13: SBOM and the release gate

**Goal:** list what is inside the release and check it for known vulnerabilities and secrets.

## Steps

```bash
make release-build     # release images from fresh bases (slow, no cache)
make sbom              # Syft: source + images → CycloneDX and SPDX in security/sbom/
make vuln-scan         # Grype on every SBOM
make secrets-scan      # Gitleaks: git history + working tree (values redacted)
make sast              # Semgrep, metrics off
make security-report   # security/vulnerability-reports/SUMMARY.md
```

1. Open `security/sbom/image-api-dev.cdx.json` and find a package (e.g. `fastapi`) with its version,
   license and purl.
2. Open `SUMMARY.md`: counts per severity per image, critical/high with fixes, secrets, Semgrep
   findings, exceptions, and the gate verdict.
3. Read `security/model-inventory.json`: the model is part of the supply chain too (revision,
   license, checksums).

## Questions

* Why does the gate block only Critical findings **with a fix**? (A finding without a fix cannot
  be fixed by rebuilding; it is reported and tracked instead.)
* Why can a secret never get an exception? (It must be rotated; hiding the finding does not make
  it safe.)

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

SBOM គឺជាបញ្ជីកញ្ចប់ software ទាំងអស់នៅក្នុង image។ ឧបករណ៍ Grype ពិនិត្យរកភាពងាយរងគ្រោះ ហើយ
Gitleaks រកពាក្យសម្ងាត់។ Release gate បដិសេធការចេញផ្សាយ បើមានបញ្ហាធ្ងន់ធ្ងរ។
