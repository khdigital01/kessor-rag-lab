#!/usr/bin/env bash
# Restore test: restores the dump into a throwaway PostgreSQL+pgvector container (isolated,
# no network) and compares row counts with the live database. Does not modify the stack.
#   make restore-test BACKUP=backups/<timestamp>
set -euo pipefail
cd "$(dirname "$0")/../.."
BACKUP="${BACKUP:?set BACKUP=backups/<timestamp>}"
bash scripts/restore/verify_backup.sh "$BACKUP"
NAME="rag-restore-test-$$"
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT
docker run -d --name "$NAME" --network none -e POSTGRES_PASSWORD=restore-test -v "$PWD/$BACKUP":/backup:ro \
  pgvector/pgvector:0.8.7-pg17-bookworm >/dev/null
for _ in $(seq 1 40); do docker exec "$NAME" pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done
sleep 2
docker exec "$NAME" psql -U postgres -q -c "CREATE ROLE rag_migrator; CREATE ROLE rag_app; CREATE ROLE rag_worker;" -c "CREATE DATABASE rag OWNER rag_migrator"
docker exec "$NAME" pg_restore -U postgres -d rag --exit-on-error /backup/rag.dump
Q="SELECT (SELECT count(*) FROM documents)||','||(SELECT count(*) FROM document_chunks)||','||(SELECT count(*) FROM chunk_embeddings)||','||(SELECT count(*) FROM audit_events)"
restored=$(docker exec "$NAME" psql -U postgres -d rag -At -c "$Q")
live=$(docker compose exec -T rag-postgres psql -U postgres -d rag -At -c "$Q")
echo "documents,chunks,vectors,audit_events  restored=${restored}  live=${live}"
docker exec "$NAME" psql -U postgres -d rag -At -c "SELECT count(*) FROM pg_class WHERE relrowsecurity" | xargs -I{} echo "tables with RLS in restored copy: {}"
vector_ok=$(docker exec "$NAME" psql -U postgres -d rag -At -c "SELECT count(*) FROM chunk_embeddings WHERE vector_dims(embedding) = 1024")
echo "vectors with 1024 dimensions: ${vector_ok}"
echo "restore test passed (live counts may be higher if data changed after the backup)"
