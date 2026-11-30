#!/usr/bin/env bash
# Restore a backup into the running stack (DESTRUCTIVE for this project's data).
#   make restore BACKUP=backups/20261128T101500Z CONFIRM=yes
set -euo pipefail
cd "$(dirname "$0")/../.."
COMPOSE="${COMPOSE:-docker compose}"
BACKUP="${BACKUP:?set BACKUP=backups/<timestamp>}"
[ "${CONFIRM:-}" = "yes" ] || { echo "Restore replaces the current database and objects. Re-run with CONFIRM=yes."; exit 1; }

bash scripts/restore/verify_backup.sh "$BACKUP"

echo "==> Stopping application services"
$COMPOSE stop rag-api rag-worker rag-scheduler rag-keycloak

echo "==> Restoring PostgreSQL databases"
for db in rag keycloak; do
  owner=$([ "$db" = rag ] && echo rag_migrator || echo keycloak)
  $COMPOSE exec -T rag-postgres psql -U postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS ${db} WITH (FORCE)" -c "CREATE DATABASE ${db} OWNER ${owner}"
  $COMPOSE exec -T rag-postgres pg_restore -U postgres -d "$db" --exit-on-error < "$BACKUP/${db}.dump"
done
$COMPOSE exec -T rag-postgres psql -U postgres -d rag -c "GRANT CONNECT ON DATABASE rag TO rag_app, rag_worker"

echo "==> Restoring object storage"
$COMPOSE run --rm --no-deps -T -v "$PWD/backups:/backups" -v "$PWD/scripts:/app/scripts:ro" rag-storage-init \
  python /app/scripts/backup/storage_sync.py import "/$BACKUP/objects"

echo "==> Starting application services"
$COMPOSE up -d rag-keycloak rag-api rag-worker rag-scheduler
echo "restore complete from $BACKUP; run 'make health' to verify"
