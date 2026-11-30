"""Initial schema: identity, knowledge, chunks, embeddings, processing, evaluation, audit.

Revision ID: 0001
Revises:
Create Date: 2026-11-28
"""
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def upgrade() -> None:
    op.execute((SQL_DIR / "0001_schema.sql").read_text())


def downgrade() -> None:
    raise RuntimeError("Downgrading the initial schema is not supported; restore from backup instead.")
