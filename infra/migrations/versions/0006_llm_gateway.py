"""Phase 2: request traces for chat and prompt preview, and the llm.use / llm.external permissions.

Additive only. `rag_requests` stores operational metadata: mode, destination, policy decision,
selected chunk IDs, stage timings and token usage. The question is stored as a SHA-256 hash and
a length; its text is stored only when LLM_DIAGNOSTIC_LOGGING=true. Prompts and answers are
never stored.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-13
"""
import sqlalchemy as sa
from alembic import op

from shared.constants import PERMISSIONS, ROLES

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

NEW_PERMISSIONS = ("llm.use", "llm.external")


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS rag_requests (
          id                    uuid PRIMARY KEY,
          org_id                uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
          user_id               uuid REFERENCES users(id) ON DELETE SET NULL,
          kind                  text NOT NULL CHECK (kind IN ('chat','preview')),
          mode                  text NOT NULL CHECK (mode IN ('retrieval_only','local_llm','external_llm')),
          search_mode           text NOT NULL,
          destination           text NOT NULL CHECK (destination IN ('none','local','external')),
          provider              text,
          model                 text,
          status                text NOT NULL,
          policy_decision       text,
          classification        text,
          external_transmission boolean NOT NULL DEFAULT false,
          question_sha256       text NOT NULL,
          question_chars        integer NOT NULL,
          question_text         text,
          selected_chunk_ids    uuid[] NOT NULL DEFAULT '{}',
          excluded              jsonb NOT NULL DEFAULT '[]',
          gateway               jsonb NOT NULL DEFAULT '{}',
          stages                jsonb NOT NULL DEFAULT '[]',
          usage                 jsonb NOT NULL DEFAULT '{}',
          latency_ms            double precision,
          error_code            text,
          created_at            timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS rag_requests_org_created ON rag_requests (org_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS rag_requests_user ON rag_requests (user_id, created_at DESC);
        COMMENT ON TABLE rag_requests IS
          'Chat and prompt-preview traces: metadata only. Prompts, answers and source text are not stored.';
        ALTER TABLE rag_requests ENABLE ROW LEVEL SECURITY;
        CREATE POLICY rag_requests_app_org ON rag_requests TO rag_app
          USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());
        CREATE POLICY rag_requests_worker_org ON rag_requests TO rag_worker
          USING (org_id = app_org_id()) WITH CHECK (org_id = app_org_id());
        GRANT SELECT, INSERT ON rag_requests TO rag_app;
        GRANT SELECT, DELETE ON rag_requests TO rag_worker;
    """)
    conn = op.get_bind()
    for key in NEW_PERMISSIONS:
        conn.execute(sa.text("INSERT INTO permissions (key, description) VALUES (:k, :d) "
                             "ON CONFLICT (key) DO UPDATE SET description = :d"), {"k": key, "d": PERMISSIONS[key]})
    for role, (_name, _desc, perms) in ROLES.items():
        for p in perms:
            if p in NEW_PERMISSIONS:
                conn.execute(sa.text(
                    "INSERT INTO role_permissions (role_id, permission_id) "
                    "SELECT r.id, p.id FROM roles r, permissions p WHERE r.key = :r AND p.key = :p "
                    "ON CONFLICT DO NOTHING"), {"r": role, "p": p})


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS rag_requests")
    op.execute("DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE key IN ('llm.use','llm.external'))")
    op.execute("DELETE FROM permissions WHERE key IN ('llm.use','llm.external')")
