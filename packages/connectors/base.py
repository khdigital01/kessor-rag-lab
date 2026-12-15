"""Connector interface.

Every connector supports: source identification, full and incremental synchronization,
per-item checksums, source metadata, permission mapping, version tracking (a changed checksum
creates a new document version), deletion handling (items missing from a full sync, or
reported deleted by an incremental sync, are archived), sync history and error reporting.
Production endpoints, schemas and credentials are NOT invented here: connectors for
the existing external knowledge base, ticket system and databases are interface stubs until integration
contracts are provided.
"""
from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


class ConnectorNotConfigured(RuntimeError):
    """Raised when a connector requires an integration contract that has not been provided."""


class ConnectorError(RuntimeError):
    pass


@dataclass
class ConnectorItem:
    external_id: str
    title: str
    filename: str
    content: bytes
    source_uri: str | None = None
    updated_at: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    source_permissions: dict[str, Any] = field(default_factory=dict)
    deleted: bool = False

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


@dataclass
class SyncBatch:
    items: Iterator[ConnectorItem]
    next_cursor: dict[str, Any]
    complete_listing: bool  # True when the listing is complete (enables deletion detection)


@dataclass
class PermissionDecision:
    classification: str
    acl_role_keys: list[str]
    acl_user_subjects: list[str]


def map_permissions(item: ConnectorItem, mapping: dict[str, Any], default_classification: str) -> PermissionDecision:
    """Map source-system permissions to KESSOR RAG Lab classification and document ACLs.

    mapping = {
      "classification_field": "visibility",
      "classification_map": {"public": "public", "staff": "internal", "secret": "restricted"},
      "acl_roles_field": "groups",
      "role_map": {"noc": "noc_engineer", "support": "support_engineer"},
      "default_acl_roles": []
    }
    Unknown source values fall back to the connector default classification (never 'public').
    """
    classification = default_classification
    field_name = mapping.get("classification_field")
    if field_name:
        raw = str(item.source_permissions.get(field_name, item.metadata.get(field_name, ""))).lower()
        classification = mapping.get("classification_map", {}).get(raw, default_classification)
    roles = list(mapping.get("default_acl_roles", []))
    roles_field = mapping.get("acl_roles_field")
    if roles_field:
        src = item.source_permissions.get(roles_field) or item.metadata.get(roles_field) or []
        role_map = mapping.get("role_map", {})
        roles += [role_map[g] for g in src if g in role_map]
    return PermissionDecision(classification=classification, acl_role_keys=sorted(set(roles)), acl_user_subjects=[])


class BaseConnector(ABC):
    connector_type: str = "base"
    supports_incremental: bool = True

    def __init__(self, config: dict[str, Any], secret: str | None = None):
        self.config = config
        self.secret = secret

    @abstractmethod
    def source_id(self) -> str:
        """Stable identifier of the source (e.g. URL, bucket/prefix)."""

    @abstractmethod
    def sync(self, mode: str, cursor: dict[str, Any]) -> SyncBatch:
        """Return items for a 'full' or 'incremental' sync starting from `cursor`."""

    def validate_config(self) -> None:  # noqa: B027 - optional hook
        return None
