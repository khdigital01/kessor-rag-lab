"""Local username/password accounts (used until company SSO is available; SSO remains supported).

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE local_credentials (
          user_id               uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          username              text NOT NULL CHECK (username ~ '^[a-z0-9][a-z0-9._-]{2,63}$'),
          password_hash         text NOT NULL,
          must_change_password  boolean NOT NULL DEFAULT true,
          password_changed_at   timestamptz NOT NULL DEFAULT now(),
          last_login_at         timestamptz,
          created_at            timestamptz NOT NULL DEFAULT now(),
          updated_at            timestamptz NOT NULL DEFAULT now()
        );
        CREATE UNIQUE INDEX local_credentials_username ON local_credentials (lower(username));
        COMMENT ON TABLE local_credentials IS
          'Local sign-in accounts. password_hash is PBKDF2-SHA256; never returned by the API.';
        -- Identity data like users: no RLS (needed before the organization is known);
        -- the API never exposes password hashes. The worker has no access.
        GRANT SELECT, INSERT, UPDATE ON local_credentials TO rag_app;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE local_credentials")
