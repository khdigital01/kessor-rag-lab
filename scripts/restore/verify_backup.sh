#!/usr/bin/env bash
# Verify backup integrity (checksums) without touching the running stack.
set -euo pipefail
BACKUP="${1:?usage: verify_backup.sh backups/<timestamp>}"
[ -f "$BACKUP/MANIFEST.sha256" ] || { echo "missing $BACKUP/MANIFEST.sha256"; exit 1; }
docker run --rm -v "$PWD/$BACKUP":/b:ro -w /b alpine:3.20 sha256sum -c -s MANIFEST.sha256 \
  && echo "checksums OK: $(wc -l < "$BACKUP/MANIFEST.sha256") files"
