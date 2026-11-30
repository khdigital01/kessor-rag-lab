#!/bin/sh
# One-shot: database migrations (as rag_migrator) followed by idempotent bootstrap data.
set -eu
cd /app
echo "running alembic migrations"
alembic -c infra/migrations/alembic.ini upgrade head
python scripts/init/bootstrap.py
echo "migrations and bootstrap complete"
