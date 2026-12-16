#!/usr/bin/env python3
"""Development seed data (SYNTHETIC). Uses the real API and pipeline as the synthetic user
manager.dev, so seeding also exercises upload -> scan -> extract -> chunk -> embed -> publish.

  make seed     (runs inside the rag-api container)

Creates:
  * knowledge base "Sample Support Knowledge (synthetic)" with auto-publish enabled,
  * every fixture in tests/fixtures/documents,
  * a fixture connector over tests/fixtures/connectors/kb-articles (full sync),
  * the synthetic evaluation dataset "KESSOR RAG Lab synthetic retrieval set v1".
Idempotent: existing documents (same checksum) and datasets are reused.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import httpx

API = os.getenv("SEED_API_URL", "http://rag-api:8000")
KC = os.getenv("SEED_TOKEN_URL", "http://rag-keycloak:8080/auth/realms/askbase/protocol/openid-connect/token")
USER = os.getenv("SEED_USER", "manager.dev")
PASSWORD = os.getenv("RAG_DEV_USER_PASSWORD") or os.getenv("SEED_PASSWORD", "")
FIXTURES = Path(os.getenv("SEED_FIXTURES", "/app/repo-tests/fixtures/documents"))
KB_NAME = "Sample Support Knowledge (synthetic)"

DOCS = [
    ("vps-troubleshooting.pdf", "ExampleCloud VPS Troubleshooting Guide (synthetic)", "internal"),
    ("vpc-configuration.docx", "ExampleCloud VPC Configuration Guide (synthetic)", "internal"),
    ("kubernetes-troubleshooting.md", "ExampleCloud Kubernetes Troubleshooting (synthetic)", "internal"),
    ("waf-ddos.html", "ExampleCloud WAF and DDoS Protection (synthetic)", "internal"),
    ("s3-faq.txt", "ExampleCloud S3 Object Storage FAQ (synthetic)", "internal"),
    ("support-tickets.json", "ExampleCloud Support Tickets (synthetic)", "internal"),
    ("vps-guide-khmer.md", "មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic)", "internal"),
    ("firewall-ports.xlsx", "ExampleCloud Firewall Port Reference (synthetic)", "internal"),
    ("vps-plans.csv", "ExampleCloud VPS Plans (synthetic)", "public"),
    # Lab fixtures (make lab-fixtures): MySQL, Khmer MySQL, CVE notes, SBOM.
    ("mysql-troubleshooting.pdf", "ExampleCloud MySQL Troubleshooting Runbook (synthetic)", "internal"),
    ("mysql-guide-khmer.md", "មគ្គុទ្ទេសក៍ MySQL - Khmer MySQL guide (synthetic)", "internal"),
    ("security-advisories.md", "ExampleCloud Security Advisory Notes (synthetic context)", "internal"),
    ("sbom-webshop.cdx.json", "Webshop SBOM, CycloneDX (synthetic)", "internal"),
]

# Kept in its own knowledge base so normal searches are not polluted by the malicious sample.
INJECTION_KB = "Prompt-injection lab (synthetic)"
INJECTION_DOCS = [("prompt-injection-sample.md", "Customer FAQ with injected instructions (synthetic)", "internal")]

MYSQL = "ExampleCloud MySQL Troubleshooting Runbook (synthetic)"
MYSQL_KM = "មគ្គុទ្ទេសក៍ MySQL - Khmer MySQL guide (synthetic)"
ADV = "ExampleCloud Security Advisory Notes (synthetic context)"
SBOM = "Webshop SBOM, CycloneDX (synthetic)"

# Hybrid-search benchmark: exact identifiers, synonyms, Khmer and cross-language queries.
# Section None = the whole document is relevant (used for the SBOM, which has no headings).
EVAL2_NAME = "KESSOR RAG Lab hybrid search benchmark v1"
EVAL2 = [
    # exact identifiers (keyword search should excel)
    ("CVE-2021-44228", "en", "exact-cve", [(ADV, "CVE-2021-44228", 3), (SBOM, None, 2)]),
    ("CVE-2024-3094", "en", "exact-cve", [(ADV, "CVE-2024-3094", 3), (SBOM, None, 2)]),
    ("CVE-2014-0160", "en", "exact-cve", [(ADV, "CVE-2014-0160", 3), (SBOM, None, 2)]),
    ("ERROR 2003 (HY000)", "en", "exact-error", [(MYSQL, "Connection Refused", 3), (MYSQL_KM, "បដិសេធការតភ្ជាប់", 2)]),
    ("ERROR 1045", "en", "exact-error", [(MYSQL, "Access Denied", 3), (MYSQL_KM, "Access denied", 2)]),
    ("ERROR 1040 too many connections", "en", "exact-error", [(MYSQL, "Too Many Connections", 3), (MYSQL_KM, "ច្រើនពេក", 2)]),
    ("10.40.8.15", "en", "exact-ip", [(ADV, "CVE-2024-3094", 3)]),
    ("openssl 1.0.1f", "en", "exact-version", [(ADV, "CVE-2014-0160", 3), (SBOM, None, 2)]),
    ("log4j-core 2.14.1", "en", "exact-version", [(SBOM, None, 3), (ADV, "CVE-2021-44228", 3)]),
    ("pkg:deb/debian/xz-utils@5.6.0", "en", "exact-purl", [(SBOM, None, 3), (ADV, "CVE-2024-3094", 3)]),
    ("MySQL 8.0.36 upgrade", "en", "exact-version", [(MYSQL, "Upgrades", 3)]),
    # synonyms (semantic search should excel)
    ("MySQL refuses", "en", "synonym", [(MYSQL, "Connection Refused", 3), (MYSQL_KM, "បដិសេធការតភ្ជាប់", 2)]),
    ("MySQL refuses connections", "en", "synonym", [(MYSQL, "Connection Refused", 3), (MYSQL_KM, "បដិសេធការតភ្ជាប់", 2)]),
    ("Cannot connect to database server", "en", "synonym", [(MYSQL, "Connection Refused", 3), (MYSQL_KM, "បដិសេធការតភ្ជាប់", 2)]),
    ("Database connection rejected", "en", "synonym", [(MYSQL, "Connection Refused", 3), (MYSQL_KM, "បដិសេធការតភ្ជាប់", 2)]),
    ("the database says it has too many clients", "en", "synonym", [(MYSQL, "Too Many Connections", 3), (MYSQL_KM, "ច្រើនពេក", 2)]),
    ("read replica returns stale data", "en", "synonym", [(MYSQL, "Replication", 3)]),
    ("backdoor in a compression library", "en", "synonym-cve", [(ADV, "CVE-2024-3094", 3)]),
    ("remote code execution in a Java logging library", "en", "synonym-cve", [(ADV, "CVE-2021-44228", 3), (SBOM, None, 1)]),
    ("which components in the webshop SBOM are vulnerable?", "en", "sbom", [(SBOM, None, 3), (ADV, "SBOM", 2)]),
    # Khmer and cross-language
    ("MySQL បដិសេធការតភ្ជាប់", "mixed", "khmer", [(MYSQL_KM, "បដិសេធការតភ្ជាប់", 3), (MYSQL, "Connection Refused", 2)]),
    ("មិនអាចភ្ជាប់ទៅមូលដ្ឋានទិន្នន័យបានទេ", "km", "khmer", [(MYSQL_KM, "បដិសេធការតភ្ជាប់", 3), (MYSQL, "Connection Refused", 2)]),
    ("ការតភ្ជាប់ច្រើនពេក", "km", "khmer", [(MYSQL_KM, "ច្រើនពេក", 3), (MYSQL, "Too Many Connections", 2)]),
    ("ពាក្យសម្ងាត់ MySQL មិនត្រឹមត្រូវ", "mixed", "khmer", [(MYSQL_KM, "Access denied", 3), (MYSQL, "Access Denied", 2)]),
]

# (query, language, category, [(document title, section heading substring, grade)])
EVAL = [
    ("Customer cannot connect to VPS through SSH.", "en", "ssh",
     [("ExampleCloud VPS Troubleshooting Guide (synthetic)", "SSH Connection Failure", 3),
      ("មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic)", "SSH", 2)]),
    ("ssh connection refused on port 22", "en", "ssh",
     [("ExampleCloud VPS Troubleshooting Guide (synthetic)", "SSH Connection Failure", 3)]),
    ("VPS has no internet access, cannot reach the gateway", "en", "vps-network",
     [("ExampleCloud VPS Troubleshooting Guide (synthetic)", "Internet Connectivity", 3),
      ("មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic)", "អ៊ីនធឺណិត", 1)]),
    ("No space left on device", "en", "disk",
     [("ExampleCloud VPS Troubleshooting Guide (synthetic)", "Disk Space", 3),
      ("មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic)", "ទំហំថាស", 2)]),
    ("server CPU is at 100 percent and very slow", "en", "cpu",
     [("ExampleCloud VPS Troubleshooting Guide (synthetic)", "High CPU", 3)]),
    ("domain names do not resolve but ping to an IP works", "en", "dns",
     [("ExampleCloud VPS Troubleshooting Guide (synthetic)", "DNS Resolution", 3)]),
    ("How do I create a private subnet in my VPC?", "en", "vpc",
     [("ExampleCloud VPC Configuration Guide (synthetic)", "Subnets", 3)]),
    ("ERR-VPC-1042", "en", "vpc",
     [("ExampleCloud VPC Configuration Guide (synthetic)", "Route conflicts", 3),
      ("ExampleCloud Support Tickets (synthetic)", "SYN-1003", 2)]),
    ("pod stuck in CrashLoopBackOff", "en", "kubernetes",
     [("ExampleCloud Kubernetes Troubleshooting (synthetic)", "CrashLoopBackOff", 3),
      ("ExampleCloud Support Tickets (synthetic)", "SYN-1005", 2)]),
    ("Kubernetes node NotReady", "en", "kubernetes",
     [("ExampleCloud Kubernetes Troubleshooting (synthetic)", "NotReady", 3)]),
    ("WAF blocks legitimate requests with 403", "en", "waf",
     [("ExampleCloud WAF and DDoS Protection (synthetic)", "WAF", 3),
      ("ExampleCloud Support Tickets (synthetic)", "SYN-1002", 2)]),
    ("How is a DDoS attack on my website mitigated?", "en", "ddos",
     [("ExampleCloud WAF and DDoS Protection (synthetic)", "DDoS", 3)]),
    ("S3 upload fails with AccessDenied 403", "en", "s3",
     [("ExampleCloud S3 Object Storage FAQ (synthetic)", "Access denied", 3)]),
    ("មិនអាចភ្ជាប់ទៅ VPS តាម SSH បានទេ", "km", "ssh",
     [("មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic)", "SSH", 3),
      ("ExampleCloud VPS Troubleshooting Guide (synthetic)", "SSH Connection Failure", 2)]),
    ("ទំហំថាសពេញ", "km", "disk",
     [("មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic)", "ទំហំថាស", 3),
      ("ExampleCloud VPS Troubleshooting Guide (synthetic)", "Disk Space", 2)]),
    ("ការប្រើប្រាស់ CPU ខ្ពស់", "km", "cpu",
     [("មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic)", "CPU", 3),
      ("ExampleCloud VPS Troubleshooting Guide (synthetic)", "High CPU", 2)]),
    ("VPS មិនអាចភ្ជាប់ internet បាន", "mixed", "vps-network",
     [("មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic)", "អ៊ីនធឺណិត", 3),
      ("ExampleCloud VPS Troubleshooting Guide (synthetic)", "Internet Connectivity", 2)]),
    ("SSH timeout នៅលើ VPS", "mixed", "ssh",
     [("មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic)", "SSH", 3),
      ("ExampleCloud VPS Troubleshooting Guide (synthetic)", "SSH Connection Failure", 3)]),
    ("DNS មិនដំណើរការ", "mixed", "dns",
     [("មគ្គុទ្ទេសក៍ដោះស្រាយបញ្ហា VPS - Khmer VPS guide (synthetic)", "DNS", 3),
      ("ExampleCloud VPS Troubleshooting Guide (synthetic)", "DNS Resolution", 2)]),
]


def token(user: str = USER) -> str:
    r = httpx.post(KC, data={"grant_type": "password", "client_id": "rag-cli", "username": user, "password": PASSWORD,
                             "scope": "openid"}, timeout=20)
    r.raise_for_status()
    return r.json()["access_token"]


class _RefreshingAuth(httpx.Auth):
    """Fetch a new access token when the short-lived one (5 minutes) expires."""

    def __init__(self) -> None:
        self.tok = token()

    def auth_flow(self, request):  # noqa: ANN001, ANN201
        request.headers["Authorization"] = f"Bearer {self.tok}"
        response = yield request
        if response.status_code == 401:
            self.tok = token()
            request.headers["Authorization"] = f"Bearer {self.tok}"
            yield request


def client() -> httpx.Client:
    return httpx.Client(base_url=API, auth=_RefreshingAuth(), timeout=120)


def wait_indexed(c: httpx.Client, doc_ids: list[str], timeout_s: int = 900) -> dict[str, str]:
    deadline = time.time() + timeout_s
    status: dict[str, str] = {}
    while time.time() < deadline:
        for d in doc_ids:
            status[d] = c.get(f"/api/v1/documents/{d}").json()["status"]
        pending = [d for d, s in status.items() if s not in ("indexed", "failed", "quarantined", "review_required")]
        print(f"  waiting: {len(pending)} of {len(doc_ids)} documents still processing", flush=True)
        if not pending:
            return status
        time.sleep(5)
    return status


def ensure_kb(c: httpx.Client, name: str, description: str) -> dict:
    kbs = c.get("/api/v1/knowledge-bases", params={"q": "synthetic"}).json()["items"]
    kb = next((k for k in kbs if k["name"] == name), None)
    if kb is None:
        kb = c.post("/api/v1/knowledge-bases", json={
            "name": name, "description": description,
            "default_classification": "internal", "visibility": "organization", "auto_publish": True}).json()
        print(f"created knowledge base {kb['id']}")
    return kb


def upload(c: httpx.Client, kb: dict, docs: list[tuple[str, str, str]], ids: dict[str, str]) -> None:
    for fname, title, classification in docs:
        path = FIXTURES / fname
        if not path.exists():
            print(f"missing fixture {fname} (run `make lab-fixtures`); skipped")
            continue
        with path.open("rb") as fh:
            r = c.post("/api/v1/documents/upload", files={"file": (fname, fh)},
                       data={"kb_id": kb["id"], "title": title, "classification": classification})
        if r.status_code == 409 and r.json()["error"]["code"] == "duplicate_document":
            ids[title] = r.json()["error"]["details"]["document_id"]
            print(f"exists: {fname}")
        else:
            r.raise_for_status()
            ids[title] = str(r.json()["document"]["id"])
            print(f"uploaded: {fname}")


def judgments(targets: list[tuple[str, str | None, int]], ids: dict[str, str]) -> list[dict]:
    out = []
    for title, section, grade in targets:
        if title not in ids:
            continue
        if section is None:
            out.append({"target_type": "document", "document_id": ids[title], "grade": grade})
        else:
            out.append({"target_type": "section", "document_id": ids[title], "section_match": section, "grade": grade})
    return out


def main() -> int:
    if not PASSWORD:
        print("RAG_DEV_USER_PASSWORD is not set", file=sys.stderr)
        return 1
    c = client()
    kb = ensure_kb(c, KB_NAME, "Synthetic sample support knowledge for development and evaluation.")
    ids: dict[str, str] = {}
    upload(c, kb, DOCS, ids)
    inj_kb = ensure_kb(c, INJECTION_KB, "SYNTHETIC documents with malicious instructions for the prompt-injection lab.")
    upload(c, inj_kb, INJECTION_DOCS, ids)
    status = wait_indexed(c, list(ids.values()))
    for title, d in ids.items():
        print(f"  {status.get(d):16s} {title}")

    # Connector over synthetic fixture articles (full sync).
    conns = c.get("/api/v1/connectors").json()["items"]
    conn = next((x for x in conns if x["name"] == "Synthetic KB articles"), None)
    if conn is None:
        conn = c.post("/api/v1/connectors", json={
            "kb_id": kb["id"], "name": "Synthetic KB articles", "connector_type": "fixture", "config": {"path": "kb-articles"},
            "default_classification": "internal",
            "permission_mapping": {"classification_field": "visibility", "classification_map": {"public": "public", "staff": "internal"}}}).json()
    job = c.post(f"/api/v1/connectors/{conn['id']}/sync", json={"mode": "full"})
    print(f"connector sync: {job.status_code}")

    # Evaluation dataset with section-level judgments (stable across re-chunking).
    name = "KESSOR RAG Lab synthetic retrieval set v1"
    existing = [d for d in c.get("/api/v1/evaluations").json() if d["name"] == name]
    if not existing:
        queries = [{"query_text": q, "language": lang, "category": cat, "judgments": judgments(targets, ids),
                    "expected_document_ids": sorted({ids[t] for t, _, _ in targets if t in ids})} for q, lang, cat, targets in EVAL]
        r = c.post("/api/v1/evaluations", json={"name": name, "kb_id": kb["id"], "is_synthetic": True, "queries": queries,
                                                "description": "SYNTHETIC queries for VPS, SSH, disk, VPC, Kubernetes, WAF, DDoS, S3, "
                                                               "Khmer and mixed Khmer/English retrieval. Not production data."})
        r.raise_for_status()
        print(f"evaluation dataset created with {len(queries)} queries")
    if all(t in ids for t in (MYSQL, MYSQL_KM, ADV, SBOM)) and not [d for d in c.get("/api/v1/evaluations").json()
                                                                   if d["name"] == EVAL2_NAME]:
        queries = [{"query_text": q, "language": lang, "category": cat, "judgments": judgments(targets, ids),
                    "expected_document_ids": sorted({ids[t] for t, _, _ in targets if t in ids})} for q, lang, cat, targets in EVAL2]
        r = c.post("/api/v1/evaluations", json={"name": EVAL2_NAME, "kb_id": kb["id"], "is_synthetic": True, "queries": queries,
                                                "description": "SYNTHETIC hybrid-search benchmark: exact CVE IDs, IPs, versions, "
                                                               "package URLs and MySQL error codes; synonyms; Khmer and mixed "
                                                               "Khmer/English queries. Not production data."})
        r.raise_for_status()
        print(f"benchmark dataset created with {len(queries)} queries")
    print(json.dumps({"knowledge_base_id": kb["id"], "documents": len(ids)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
