"""Recompute chunk_revisions.identifiers from each revision's own content (idempotent).

Run as the schema owner through the migration service:  make backfill-identifiers

`identifiers` is a derived column (shared.identifiers.index_values). It is filled when a revision
is written; this script repairs revisions written by a process that ran older code (for example a
Celery worker started before the column existed) or after the extraction rules change. Only the
derived column is updated: content, checksums, embeddings and publication state are untouched,
so no re-embedding is needed. Prints counts only, never chunk text.
"""
import sqlalchemy as sa

from shared.config import get_settings
from shared.identifiers import index_values


def main() -> None:
    engine = sa.create_engine(get_settings().database_url, poolclass=sa.pool.NullPool)
    scanned = changed = 0
    with engine.begin() as conn:
        rows = conn.execute(sa.text("SELECT id, content, identifiers FROM chunk_revisions")).fetchall()
        for rid, content, current in rows:
            scanned += 1
            values = index_values(content or "")
            if sorted(values) != sorted(current or []):
                conn.execute(sa.text("UPDATE chunk_revisions SET identifiers = :v WHERE id = :id"), {"v": values, "id": rid})
                changed += 1
        filled = conn.execute(sa.text("SELECT count(*) FROM chunk_revisions WHERE cardinality(identifiers) > 0")).scalar()
    print(f"revisions scanned: {scanned}, updated: {changed}, with identifiers now: {filled}")


if __name__ == "__main__":
    main()
