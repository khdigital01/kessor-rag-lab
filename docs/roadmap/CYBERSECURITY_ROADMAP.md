# Cybersecurity extensions: interfaces and roadmap (Phase 4, documentation only)

Nothing on this page is implemented yet beyond what already exists (exact identifiers, SBOM
fixtures, connectors). It describes how future cybersecurity sources plug into KESSOR RAG Lab without
changing the retrieval core.

## Principle: structured data stays structured

Embeddings are good for prose (advisories, runbooks, policies). Structured facts (a CVE's CVSS
score, affected version ranges, an SBOM's component list, an IOC) need **relational queries and
exact matching**, not similarity search. The plan therefore has two lanes:

```mermaid
flowchart LR
  SRC[CVE feeds · SBOMs · threat intel · policies] --> SPLIT{Content type}
  SPLIT -- prose --> DOCS[Documents → chunks → embeddings<br/>existing pipeline]
  SPLIT -- structured --> TAB[(Typed tables<br/>vulnerabilities, components, indicators)]
  DOCS --> HY[Hybrid search + exact identifiers]
  TAB --> SQL[Parameterized relational queries]
  HY & SQL --> CTX[Context builder: cites both kinds of source]
```

## Existing extension points

| Interface | Where | Use for |
|---|---|---|
| `BaseConnector.sync(mode, cursor) -> SyncBatch` | `packages/connectors/base.py` | pulling documents from a feed (advisories, policy repositories) with incremental cursors and per-item permissions (`PermissionDecision`) |
| Parsers (`packages/parsers/*`) | one class per format | CycloneDX/SPDX JSON, CSAF advisories, STIX bundles rendered as readable text for the prose lane |
| `shared.identifiers` | `extract_identifiers`, `index_values`, `query_identifiers` | adding identifier kinds (e.g. CPE, MITRE ATT&CK technique IDs `T1059`, KEV flags) |
| `LLMProvider` | `packages/llm/providers/base.py` | new model runtimes without touching the gateway |
| Evaluation datasets | `/api/v1/evaluations` | domain query sets (CVE, SBOM, IOC) with judgments |

## Proposed interfaces (not implemented)

```python
class StructuredSource(Protocol):
    """A feed of typed records (CVE, SBOM component, indicator), synced into its own table."""
    kind: str                                   # "vulnerability" | "component" | "indicator"
    def sync(self, cursor: dict) -> tuple[list[dict], dict]: ...   # records, next cursor
    def schema(self) -> dict: ...               # JSON schema of a record

class StructuredRetriever(Protocol):
    """Exact/relational lookup used next to hybrid search for questions that mention identifiers."""
    def lookup(self, identifiers: list[Identifier], principal: PrincipalView) -> list[dict]: ...
```

Both must respect organization isolation (`org_id` + row-level security) and classification like
documents do.

## Roadmap

| Area | First step | Depends on |
|---|---|---|
| CVE databases | NVD/OSV/CSAF importer → `vulnerabilities` table (id, CVSS, CWE, affected ranges, KEV flag); advisories as documents | StructuredSource |
| SBOM ingestion | CycloneDX/SPDX importer → `components` (purl, version, license, hashes); join with vulnerabilities by purl/CPE | exact identifiers (done) |
| Vulnerability intelligence | "Which of our SBOM components are affected by CVE-X?" answered by SQL, explained by retrieved advisories | both lanes |
| Threat intelligence | STIX/TAXII indicators → `indicators` (type, value, confidence, TLP → classification mapping) | classification policy |
| Security policies, incident response | policy documents with owners and review dates; IR runbooks | existing pipeline |
| IT / IoT / ICS-OT security | domain-specific identifier kinds (CPE, vendor advisory IDs, Modbus/OPC UA terms) and Khmer glossaries | identifiers, evaluation |
| AI governance | model inventory and SBOM for models (CycloneDX ML-BOM), policy checks in the release gate | security/ |
| Agentic RAG | tools only behind the gateway, allow-listed, read-only by default, every call audited | LLM gateway, threat model update |
| Reranking | local cross-encoder behind a feature flag, evaluated against the benchmark | evaluation |
| BGE-M3 sparse / multi-vector | separate, documented retrieval capability (not PostgreSQL FTS) | evaluation, storage |
| Egress proxy | dedicated container for external LLM calls; remove `application_network` from `rag-api` | deployment |
| GPU embeddings | optional CUDA/ROCm image variant | packaging |
