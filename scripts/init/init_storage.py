#!/usr/bin/env python3
"""One-shot: create the private document bucket if it does not exist (retries while storage boots)."""
from __future__ import annotations

import sys
import time

from shared.storage import get_storage


def main() -> int:
    last = None
    for _ in range(30):
        try:
            created = get_storage().ensure_bucket()
            print(f"bucket {'created' if created else 'exists'}: {get_storage().bucket}")
            return 0
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2)
    print(f"storage init failed: {type(last).__name__}: {last}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
