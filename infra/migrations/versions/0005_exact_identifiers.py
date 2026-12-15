"""Exact identifiers for keyword search (CVE, GHSA, CWE, IP, domain, hash, version, package, error code).

Additive and non-destructive: adds a derived text-array column with a GIN index and fills it
for existing chunk revisions from their own content. No existing column or row is removed.
The column inherits the row-level security of chunk_revisions.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-13
"""
import sqlalchemy as sa
from alembic import op

from shared.identifiers import index_values

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE chunk_revisions ADD COLUMN IF NOT EXISTS identifiers text[] NOT NULL DEFAULT '{}'")
    op.execute("COMMENT ON COLUMN chunk_revisions.identifiers IS "
               "'Lower-cased exact identifiers extracted from content (shared.identifiers); matched by equality in keyword search'")
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, content FROM chunk_revisions")).fetchall()
    for rid, content in rows:
        values = index_values(content or "")
        if values:
            conn.execute(sa.text("UPDATE chunk_revisions SET identifiers = :v WHERE id = :id"), {"v": values, "id": rid})
    op.execute("CREATE INDEX IF NOT EXISTS chunk_revisions_identifiers ON chunk_revisions USING gin (identifiers)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS chunk_revisions_identifiers")
    op.execute("ALTER TABLE chunk_revisions DROP COLUMN IF EXISTS identifiers")
