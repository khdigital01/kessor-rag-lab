"""S3-compatible object storage (SeaweedFS in development, external S3 in production).

Key layout (all private, no public ACLs):
  quarantine/{org}/{document}/{version}/upload   uploaded, not yet malware-scanned
  originals/{org}/{document}/{version}/{name}    scanned clean originals
  extracted/{org}/{document}/{version}.json      structured extraction artifact
  quarantined/{org}/{document}/{version}/upload  files that failed malware scanning
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import IO, Any

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from .config import get_settings

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(name: str, default: str = "file") -> str:
    name = name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    name = _SAFE_NAME.sub("_", name).strip("._") or default
    return name[:120]


class ObjectStorage:
    def __init__(self) -> None:
        s = get_settings()
        self.bucket = s.s3_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=s.s3_endpoint_url,
            region_name=s.s3_region,
            aws_access_key_id=s.s3_access_key,
            aws_secret_access_key=s.s3_secret_key,
            verify=s.s3_verify_tls,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                retries={"max_attempts": 4, "mode": "standard"},
                connect_timeout=5,
                read_timeout=60,
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )

    # -------------------------------------------------------------- objects
    def put_file(self, key: str, fileobj: IO[bytes], content_type: str = "application/octet-stream",
                 metadata: dict[str, str] | None = None) -> None:
        self.client.upload_fileobj(
            fileobj, self.bucket, key, ExtraArgs={"ContentType": content_type, "Metadata": metadata or {}}
        )

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def get_bytes(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def download_to(self, key: str, path: str) -> None:
        self.client.download_file(self.bucket, key, path)

    def stream(self, key: str) -> Any:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"]

    def copy(self, src: str, dst: str) -> None:
        self.client.copy_object(Bucket=self.bucket, Key=dst, CopySource={"Bucket": self.bucket, "Key": src})

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def delete_prefix(self, prefix: str) -> int:
        n = 0
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                self.client.delete_object(Bucket=self.bucket, Key=obj["Key"])
                n += 1
        return n

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False

    def usage_bytes(self, prefix: str = "") -> int:
        total = 0
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            total += sum(o["Size"] for o in page.get("Contents", []))
        return total

    # -------------------------------------------------------------- bucket
    def ensure_bucket(self) -> bool:
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return False
        except ClientError:
            self.client.create_bucket(Bucket=self.bucket)
            return True

    def ping(self) -> bool:
        self.client.head_bucket(Bucket=self.bucket)
        return True


@lru_cache
def get_storage() -> ObjectStorage:
    return ObjectStorage()


def quarantine_key(org_id: Any, doc_id: Any, version_id: Any) -> str:
    return f"quarantine/{org_id}/{doc_id}/{version_id}/upload"


def original_key(org_id: Any, doc_id: Any, version_id: Any, filename: str) -> str:
    return f"originals/{org_id}/{doc_id}/{version_id}/{safe_filename(filename)}"


def extracted_key(org_id: Any, doc_id: Any, version_id: Any) -> str:
    return f"extracted/{org_id}/{doc_id}/{version_id}.json"


def quarantined_key(org_id: Any, doc_id: Any, version_id: Any) -> str:
    return f"quarantined/{org_id}/{doc_id}/{version_id}/upload"
