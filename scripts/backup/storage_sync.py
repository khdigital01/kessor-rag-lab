#!/usr/bin/env python3
"""Export or import every object of the document bucket (runs inside an API-image container).

  storage_sync.py export <dir>   download all objects to <dir>/<key>
  storage_sync.py import <dir>   upload all files under <dir> back to the bucket
"""
from __future__ import annotations

import sys
from pathlib import Path

from shared.storage import get_storage


def export(dest: Path) -> int:
    s = get_storage()
    n = 0
    for page in s.client.get_paginator("list_objects_v2").paginate(Bucket=s.bucket):
        for obj in page.get("Contents", []):
            target = dest / obj["Key"]
            target.parent.mkdir(parents=True, exist_ok=True)
            s.download_to(obj["Key"], str(target))
            n += 1
    print(f"exported {n} objects")
    return 0


def import_(src: Path) -> int:
    s = get_storage()
    s.ensure_bucket()
    n = 0
    for f in sorted(p for p in src.rglob("*") if p.is_file()):
        with f.open("rb") as fh:
            s.put_file(str(f.relative_to(src)), fh)
        n += 1
    print(f"imported {n} objects")
    return 0


if __name__ == "__main__":
    mode, path = sys.argv[1], Path(sys.argv[2])
    sys.exit(export(path) if mode == "export" else import_(path))
