"""Domain constants shared by the API, worker and database migrations."""
from __future__ import annotations

CLASSIFICATIONS = ("public", "internal", "confidential", "restricted")
CLASSIFICATION_LEVEL = {name: i for i, name in enumerate(CLASSIFICATIONS)}

DOCUMENT_STATUSES = (
    "uploaded",
    "scanning",
    "extracting",
    "extracted",
    "chunking",
    "review_required",
    "approved",
    "embedding",
    "indexed",
    "failed",
    "quarantined",
    "archived",
)

REVIEW_STATUSES = ("pending", "edited", "approved", "excluded")
EMBEDDING_STATUSES = ("not_embedded", "queued", "embedded", "stale", "failed", "not_required")
CHUNK_SET_STATUSES = ("draft", "published", "superseded", "discarded")
JOB_STATUSES = ("queued", "running", "succeeded", "failed", "cancelled")

PERMISSIONS: dict[str, str] = {
    "knowledge.read": "View knowledge bases",
    "knowledge.create": "Create knowledge bases",
    "knowledge.update": "Update knowledge bases and their permissions",
    "knowledge.delete": "Delete knowledge bases",
    "document.upload": "Upload and import documents",
    "document.read": "Read documents and extracted text",
    "chunk.preview": "Preview and generate draft chunks",
    "chunk.edit": "Edit, split, merge and exclude chunks",
    "chunk.approve": "Approve chunks and publish searchable versions",
    "embedding.generate": "Run local embedding jobs",
    "search.execute": "Run searches in the Search Lab",
    "evaluation.manage": "Manage evaluation datasets and runs",
    "connector.manage": "Manage knowledge connectors",
    "audit.read": "Read audit events",
    "system.configure": "Configure the platform, users and roles",
    "llm.use": "Generate answers with the approved local language model (policy permitting)",
    "llm.external": "Send approved public context to the external language model (policy permitting)",
}

_ALL = list(PERMISSIONS)
_ENGINEER = ["knowledge.read", "document.read", "document.upload", "chunk.preview", "chunk.edit", "search.execute", "llm.use"]

# Role key -> (display name, description, permissions). Clearance is separate from roles:
# a Platform Administrator does not automatically see confidential or restricted documents.
ROLES: dict[str, tuple[str, str, list[str]]] = {
    "platform_admin": ("Platform Administrator", "Operates the platform; data access still requires clearance and ACLs.", _ALL),
    "knowledge_manager": (
        "Knowledge Manager",
        "Owns knowledge bases and the ingestion pipeline.",
        [
            "knowledge.read", "knowledge.create", "knowledge.update", "knowledge.delete", "document.upload",
            "document.read", "chunk.preview", "chunk.edit", "chunk.approve", "embedding.generate",
            "search.execute", "evaluation.manage", "connector.manage", "llm.use",
        ],
    ),
    "support_engineer": ("Support Engineer", "Customer support engineering.", _ENGINEER),
    "noc_engineer": ("NOC Engineer", "Network operations centre.", _ENGINEER),
    "system_engineer": ("System Engineer", "Compute and OS engineering.", _ENGINEER),
    "network_engineer": ("Network Engineer", "Network engineering.", _ENGINEER),
    "security_engineer": (
        "Security Engineer",
        "Security operations; manages clearances and reviews audit events.",
        _ENGINEER + ["audit.read"],
    ),
    "knowledge_reviewer": (
        "Knowledge Reviewer",
        "Reviews and approves chunks before they become searchable.",
        ["knowledge.read", "document.read", "chunk.preview", "chunk.edit", "chunk.approve", "search.execute", "evaluation.manage",
         "llm.use"],
    ),
    "read_only_user": ("Read-only User", "Searches approved knowledge.",
                       ["knowledge.read", "document.read", "search.execute", "llm.use"]),
    "auditor": ("Auditor", "Reads audit trails.", ["knowledge.read", "document.read", "audit.read"]),
}

# Roles allowed to change user clearance (never their own, never above their own clearance).
CLEARANCE_MANAGER_ROLES = {"security_engineer", "platform_admin"}

SUPPORTED_SOURCE_TYPES = ("upload", "manual", "ticket_import", "connector")
CONNECTOR_TYPES = ("external_kb", "ticket_system", "s3", "website", "rest_api", "database", "fixture")
