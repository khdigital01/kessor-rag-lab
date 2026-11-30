#!/usr/bin/env python3
"""Development seed data (SYNTHETIC). Uses the real API and pipeline as the synthetic user
manager.dev, so seeding also exercises upload -> scan -> extract -> chunk -> embed -> publish.

  make seed     (runs inside the rag-api container)

Creates:
  * knowledge base "Sample Support Knowledge (synthetic)" with auto-publish enabled,
  * every fixture in tests/fixtures/documents,
  * a fixture connector over tests/fixtures/connectors/kb-articles (full sync),
  * the synthetic evaluation dataset "AskBase synthetic retrieval set v1".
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


def main() -> int:
    if not PASSWORD:
        print("RAG_DEV_USER_PASSWORD is not set", file=sys.stderr)
        return 1
    c = client()
    kbs = c.get("/api/v1/knowledge-bases", params={"q": "synthetic"}).json()["items"]
    kb = next((k for k in kbs if k["name"] == KB_NAME), None)
    if kb is None:
        kb = c.post("/api/v1/knowledge-bases", json={
            "name": KB_NAME, "description": "Synthetic sample support knowledge for development and evaluation.",
            "default_classification": "internal", "visibility": "organization", "auto_publish": True}).json()
        print(f"created knowledge base {kb['id']}")
    ids: dict[str, str] = {}
    for fname, title, classification in DOCS:
        path = FIXTURES / fname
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
    name = "AskBase synthetic retrieval set v1"
    existing = [d for d in c.get("/api/v1/evaluations").json() if d["name"] == name]
    if not existing:
        queries = []
        for q, lang, cat, targets in EVAL:
            judg = [{"target_type": "section", "document_id": ids[t], "section_match": sec, "grade": g} for t, sec, g in targets if t in ids]
            queries.append({"query_text": q, "language": lang, "category": cat, "judgments": judg,
                            "expected_document_ids": sorted({ids[t] for t, _, _ in targets if t in ids})})
        r = c.post("/api/v1/evaluations", json={"name": name, "kb_id": kb["id"], "is_synthetic": True, "queries": queries,
                                                "description": "SYNTHETIC queries for VPS, SSH, disk, VPC, Kubernetes, WAF, DDoS, S3, "
                                                               "Khmer and mixed Khmer/English retrieval. Not production data."})
        r.raise_for_status()
        print(f"evaluation dataset created with {len(queries)} queries")
    print(json.dumps({"knowledge_base_id": kb["id"], "documents": len(ids)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
