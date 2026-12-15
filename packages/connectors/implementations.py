"""Connector implementations."""
from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from security.ssrf import OutboundPolicy, safe_fetch, validate_url

from .base import BaseConnector, ConnectorError, ConnectorItem, ConnectorNotConfigured, SyncBatch

ALLOWED_FIXTURE_SUFFIXES = {".md", ".txt", ".json", ".html", ".csv"}


class FixtureConnector(BaseConnector):
    """Synthetic development source: a directory of fixture files mounted read-only.

    Used to exercise the connector pipeline end-to-end without any external system.
    `config = {"path": "<subdirectory of CONNECTOR_FIXTURE_DIR>"}`.
    """

    connector_type = "fixture"

    def __init__(self, config: dict[str, Any], secret: str | None = None, root: str = "/app/fixtures/connectors"):
        super().__init__(config, secret)
        self.root = Path(root).resolve()

    def _dir(self) -> Path:
        d = (self.root / self.config.get("path", "")).resolve()
        if self.root not in d.parents and d != self.root:
            raise ConnectorError("Fixture path escapes the fixture directory")
        return d

    def source_id(self) -> str:
        return f"fixture://{self.config.get('path', '')}"

    def validate_config(self) -> None:
        if not self._dir().is_dir():
            raise ConnectorError("Fixture directory does not exist")

    def sync(self, mode: str, cursor: dict[str, Any]) -> SyncBatch:
        d = self._dir()
        since = cursor.get("max_mtime", 0) if mode == "incremental" else 0
        files = sorted(p for p in d.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_FIXTURE_SUFFIXES
                       and not p.name.endswith(".meta.json"))  # sidecar metadata, not documents
        max_mtime = max([since] + [p.stat().st_mtime for p in files])

        def items() -> Iterator[ConnectorItem]:
            for p in files:
                if p.stat().st_mtime <= since:
                    continue
                meta_path = p.with_suffix(p.suffix + ".meta.json")
                meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
                yield ConnectorItem(
                    external_id=p.name,
                    title=meta.get("title") or p.stem.replace("-", " ").title(),
                    filename=p.name,
                    content=p.read_bytes(),
                    source_uri=f"{self.source_id()}/{p.name}",
                    updated_at=datetime.fromtimestamp(p.stat().st_mtime, UTC),
                    metadata={k: v for k, v in meta.items() if k != "permissions"},
                    source_permissions=meta.get("permissions", {}),
                )

        return SyncBatch(items=items(), next_cursor={"max_mtime": max_mtime}, complete_listing=(mode == "full"))


class WebsiteConnector(BaseConnector):
    """Approved websites. `config = {"urls": [...], "allowed_hosts": [...]}`.

    Every URL is validated against the allow-list and SSRF rules before and after connecting.
    """

    connector_type = "website"
    supports_incremental = False

    def __init__(self, config: dict[str, Any], secret: str | None = None, policy: OutboundPolicy | None = None):
        super().__init__(config, secret)
        hosts = tuple(config.get("allowed_hosts") or [urlsplit(u).hostname for u in config.get("urls", []) if urlsplit(u).hostname])
        self.policy = policy or OutboundPolicy(allowed_hosts=hosts)

    def source_id(self) -> str:
        return "website:" + ",".join(sorted(self.policy.allowed_hosts))

    def validate_config(self) -> None:
        urls = self.config.get("urls") or []
        if not urls or len(urls) > 500:
            raise ConnectorError("Provide between 1 and 500 URLs")
        for u in urls:
            validate_url(u, self.policy)

    def sync(self, mode: str, cursor: dict[str, Any]) -> SyncBatch:
        def items() -> Iterator[ConnectorItem]:
            for url in self.config.get("urls", []):
                body, ctype, final = safe_fetch(url, self.policy)
                if "html" not in ctype and "text" not in ctype:
                    continue
                name = (urlsplit(final).path.rsplit("/", 1)[-1] or "index") + (".html" if "html" in ctype else ".txt")
                yield ConnectorItem(external_id=url, title=url, filename=name, content=body, source_uri=final,
                                    metadata={"content_type": ctype})

        return SyncBatch(items=items(), next_cursor={}, complete_listing=True)


class RestApiConnector(BaseConnector):
    """Generic read-only REST JSON source. `config = {"url", "items_path", "id_field", "title_field",
    "updated_field", "allowed_hosts"}`; an optional bearer token comes from a secret reference."""

    connector_type = "rest_api"

    def __init__(self, config: dict[str, Any], secret: str | None = None, policy: OutboundPolicy | None = None):
        super().__init__(config, secret)
        host = urlsplit(config.get("url", "")).hostname
        self.policy = policy or OutboundPolicy(allowed_hosts=tuple(config.get("allowed_hosts") or ([host] if host else [])))

    def source_id(self) -> str:
        return f"rest:{self.config.get('url')}"

    def validate_config(self) -> None:
        validate_url(self.config.get("url", ""), self.policy)

    def sync(self, mode: str, cursor: dict[str, Any]) -> SyncBatch:
        headers = {"Accept": "application/json", "User-Agent": "kessor-rag-lab-connector/1.0"}
        if self.secret:
            headers["Authorization"] = f"Bearer {self.secret}"
        body, _, _ = safe_fetch(self.config["url"], self.policy, headers=headers)
        data = json.loads(body)
        for part in (self.config.get("items_path") or "").split("."):
            if part:
                data = data.get(part, []) if isinstance(data, dict) else []
        id_f, title_f, upd_f = self.config.get("id_field", "id"), self.config.get("title_field", "title"), self.config.get("updated_field")
        since = cursor.get("updated_after") if mode == "incremental" else None
        newest = since

        records = [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []
        for r in records:
            if upd_f and r.get(upd_f) and (newest is None or str(r[upd_f]) > newest):
                newest = str(r[upd_f])

        def items() -> Iterator[ConnectorItem]:
            for r in records:
                if since and upd_f and str(r.get(upd_f, "")) <= since:
                    continue
                rid = str(r.get(id_f))
                yield ConnectorItem(external_id=rid, title=str(r.get(title_f) or rid), filename=f"{rid}.json",
                                    content=json.dumps(r, ensure_ascii=False, sort_keys=True).encode(),
                                    deleted=bool(r.get("deleted")), metadata={"source": self.source_id()})

        return SyncBatch(items=items(), next_cursor={"updated_after": newest} if newest else {}, complete_listing=(mode == "full"))


class S3Connector(BaseConnector):
    """S3-compatible bucket/prefix (e.g. external S3). Credentials come from a secret reference
    in the form 'ACCESS_KEY:SECRET_KEY'; the endpoint must be on the allow-list."""

    connector_type = "s3"

    def source_id(self) -> str:
        return f"s3://{self.config.get('bucket')}/{self.config.get('prefix', '')}"

    def validate_config(self) -> None:
        if not self.config.get("bucket") or not self.config.get("endpoint_url"):
            raise ConnectorError("bucket and endpoint_url are required")
        host = urlsplit(self.config["endpoint_url"]).hostname or ""
        validate_url(self.config["endpoint_url"], OutboundPolicy(
            allowed_hosts=tuple(self.config.get("allowed_hosts") or [host]),
            allow_private=bool(self.config.get("private_endpoint")),
            allowed_ports=tuple(self.config.get("allowed_ports") or (80, 443)),
        ))

    def sync(self, mode: str, cursor: dict[str, Any]) -> SyncBatch:
        import boto3
        from botocore.client import Config

        self.validate_config()
        if not self.secret or ":" not in self.secret:
            raise ConnectorNotConfigured("S3 connector credentials (secret reference) are not configured")
        ak, sk = self.secret.split(":", 1)
        client = boto3.client("s3", endpoint_url=self.config["endpoint_url"], aws_access_key_id=ak, aws_secret_access_key=sk,
                              config=Config(s3={"addressing_style": "path"}, request_checksum_calculation="when_required"))
        bucket, prefix = self.config["bucket"], self.config.get("prefix", "")
        known: dict[str, str] = cursor.get("etags", {}) if mode == "incremental" else {}
        listing: dict[str, str] = {}
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
            for o in page.get("Contents", []):
                listing[o["Key"]] = o["ETag"]

        def items() -> Iterator[ConnectorItem]:
            for key, etag in listing.items():
                if known.get(key) == etag or key.endswith("/"):
                    continue
                if o_size := client.head_object(Bucket=bucket, Key=key)["ContentLength"]:
                    if o_size > 25 * 1024 * 1024:
                        continue
                body = client.get_object(Bucket=bucket, Key=key)["Body"].read()
                yield ConnectorItem(external_id=key, title=key.rsplit("/", 1)[-1], filename=key.rsplit("/", 1)[-1], content=body,
                                    source_uri=f"s3://{bucket}/{key}", metadata={"etag": etag})
            if mode == "incremental":
                for key in set(known) - set(listing):
                    yield ConnectorItem(external_id=key, title=key, filename=key, content=b"", deleted=True)

        return SyncBatch(items=items(), next_cursor={"etags": listing}, complete_listing=(mode == "full"))


class _ContractPending(BaseConnector):
    contract_name = "integration"

    def source_id(self) -> str:
        return f"{self.connector_type}:pending-contract"

    def validate_config(self) -> None:
        raise ConnectorNotConfigured(
            f"The {self.contract_name} integration contract (endpoint, schema, credentials) has not been provided. "
            "Use the REST API, S3 or fixture connector until it is."
        )

    def sync(self, mode: str, cursor: dict[str, Any]) -> SyncBatch:
        self.validate_config()
        raise AssertionError("unreachable")


class ExternalKbConnector(_ContractPending):
    connector_type = "external_kb"
    contract_name = "existing external knowledge base"


class TicketSystemConnector(_ContractPending):
    connector_type = "ticket_system"
    contract_name = "existing ticket system"


class DatabaseConnector(_ContractPending):
    connector_type = "database"
    contract_name = "read-only database source"


def build_connector(connector_type: str, config: dict[str, Any], secret: str | None = None, fixture_root: str | None = None,
                    allowed_hosts: tuple[str, ...] = (), allow_private: bool = False) -> BaseConnector:
    if connector_type == "fixture":
        return FixtureConnector(config, secret, root=fixture_root or "/app/fixtures/connectors")
    if connector_type == "website":
        hosts = tuple(config.get("allowed_hosts") or ()) or allowed_hosts
        return WebsiteConnector(config, secret, OutboundPolicy(allowed_hosts=hosts, allow_private=allow_private))
    if connector_type == "rest_api":
        hosts = tuple(config.get("allowed_hosts") or ()) or allowed_hosts
        return RestApiConnector(config, secret, OutboundPolicy(allowed_hosts=hosts, allow_private=allow_private))
    if connector_type == "s3":
        return S3Connector(config, secret)
    if connector_type == "external_kb":
        return ExternalKbConnector(config, secret)
    if connector_type == "ticket_system":
        return TicketSystemConnector(config, secret)
    if connector_type == "database":
        return DatabaseConnector(config, secret)
    raise ConnectorError(f"Unknown connector type '{connector_type}'")
