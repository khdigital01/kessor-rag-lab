#!/usr/bin/env bash
# Docker-based backup (no host PostgreSQL client needed).
#   make backup                      -> backups/<UTC timestamp>/
# Contents:
#   rag.dump           PostgreSQL custom-format dump of the application database (documents,
#                      chunks, revisions, vectors, chunking configurations, evaluation, audit)
#   keycloak.dump      Keycloak database (authentication configuration and users)
#   objects/           original documents and extracted artifacts from object storage
#   model/             embedding model manifest and preparation record (weights are re-downloadable)
#   realm/             Keycloak realm import files from the repository
#   MANIFEST.sha256    checksums of every file (verified by `make backup-verify`)
set -euo pipefail
cd "$(dirname "$0")/../.."
COMPOSE="${COMPOSE:-docker compose}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="backups/${STAMP}"
RETENTION_DAYS="${RAG_BACKUP_RETENTION_DAYS:-14}"
mkdir -p "$DEST/objects" "$DEST/model" "$DEST/realm"
chmod 777 "$DEST" "$DEST/objects"

echo "==> PostgreSQL (rag)"
$COMPOSE exec -T rag-postgres pg_dump -U postgres -d rag -Fc > "$DEST/rag.dump"
echo "==> PostgreSQL (keycloak)"
$COMPOSE exec -T rag-postgres pg_dump -U postgres -d keycloak -Fc > "$DEST/keycloak.dump"
echo "==> Readable configuration exports"
$COMPOSE exec -T rag-postgres psql -U postgres -d rag -At -c \
  "SELECT json_agg(row_to_json(c)) FROM (SELECT id, org_id, kb_id, name, strategy, params, is_default FROM chunking_configurations) c" > "$DEST/chunking_configurations.json"
$COMPOSE exec -T rag-postgres psql -U postgres -d rag -At -c \
  "SELECT json_agg(row_to_json(m)) FROM embedding_models m" > "$DEST/embedding_models.json"

echo "==> Object storage"
$COMPOSE run --rm --no-deps -T -v "$PWD/backups:/backups" -v "$PWD/scripts:/app/scripts:ro" rag-storage-init \
  python /app/scripts/backup/storage_sync.py export "/backups/${STAMP}/objects"

echo "==> Model metadata and realm files"
cp scripts/models/bge-m3.manifest.json "$DEST/model/"
docker run --rm -v askbase_model_cache:/models:ro alpine:3.20 sh -c 'cat /models/bge-m3/*/.prepared.json' > "$DEST/model/prepared.json" || true
cp infra/keycloak/*.json "$DEST/realm/"

echo "==> Checksums"
docker run --rm -v "$PWD/$DEST":/b -w /b alpine:3.20 sh -c 'find . -type f ! -name MANIFEST.sha256 -exec sha256sum {} + | sort -k2 > MANIFEST.sha256'
du -sh "$DEST"

echo "==> Retention: removing backups older than ${RETENTION_DAYS} days"
# Only directories named exactly like a backup timestamp (e.g. 20261128T101500Z) are eligible.
find backups -mindepth 1 -maxdepth 1 -type d -name '20[0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z' \
  -mtime "+${RETENTION_DAYS}" -print -exec rm -r {} +

echo "backup complete: $DEST"
echo "Encrypt before moving off-host, e.g.: tar -C backups -cz ${STAMP} | age -r <recipient> > ${STAMP}.tar.gz.age"
