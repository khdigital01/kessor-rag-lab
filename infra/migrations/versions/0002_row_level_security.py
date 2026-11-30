"""Row-level security policies, authorization functions and least-privilege grants.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-28
"""
from pathlib import Path

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def upgrade() -> None:
    op.execute((SQL_DIR / "0002_security.sql").read_text())


def downgrade() -> None:
    raise RuntimeError("Removing row-level security is not supported.")
