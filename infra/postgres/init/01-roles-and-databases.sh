#!/bin/bash
# Runs once, on first initialization of the data volume, as the PostgreSQL superuser.
# Creates separate migration and runtime roles (none of them SUPERUSER or BYPASSRLS),
# the application database, the Keycloak database and the required extensions.
set -euo pipefail

secret() {
  local name="$1" file_var="${1}_FILE"
  if [ -n "${!file_var:-}" ] && [ -f "${!file_var}" ]; then cat "${!file_var}"; else printf '%s' "${!name:-}"; fi
}

MIGRATOR_PW="$(secret RAG_MIGRATOR_PASSWORD)"
APP_PW="$(secret RAG_APP_PASSWORD)"
WORKER_PW="$(secret RAG_WORKER_PASSWORD)"
KC_PW="$(secret KEYCLOAK_DB_PASSWORD)"
for v in MIGRATOR_PW APP_PW WORKER_PW KC_PW; do
  if [ -z "${!v}" ]; then echo "missing password for $v" >&2; exit 1; fi
done

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v mp="$MIGRATOR_PW" -v ap="$APP_PW" -v wp="$WORKER_PW" -v kp="$KC_PW" <<'EOSQL'
CREATE ROLE rag_migrator LOGIN PASSWORD :'mp' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE rag_app      LOGIN PASSWORD :'ap' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS CONNECTION LIMIT 60;
CREATE ROLE rag_worker   LOGIN PASSWORD :'wp' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS CONNECTION LIMIT 40;
CREATE ROLE keycloak     LOGIN PASSWORD :'kp' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;

CREATE DATABASE rag OWNER rag_migrator ENCODING 'UTF8' TEMPLATE template0;
CREATE DATABASE keycloak OWNER keycloak ENCODING 'UTF8' TEMPLATE template0;
REVOKE ALL ON DATABASE rag FROM PUBLIC;
REVOKE ALL ON DATABASE keycloak FROM PUBLIC;
GRANT CONNECT ON DATABASE rag TO rag_migrator, rag_app, rag_worker;
GRANT CONNECT ON DATABASE keycloak TO keycloak;
ALTER ROLE rag_app SET statement_timeout = '30s';
ALTER ROLE rag_worker SET statement_timeout = '15min';
EOSQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname rag <<'EOSQL'
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO rag_app, rag_worker;
GRANT USAGE, CREATE ON SCHEMA public TO rag_migrator;
EOSQL

echo "askbase: roles, databases and extensions created"
