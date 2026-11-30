"""Reference data: permissions, roles and role-permission mapping.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-28
"""
import sqlalchemy as sa
from alembic import op

from shared.constants import PERMISSIONS, ROLES

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    for key, desc in PERMISSIONS.items():
        conn.execute(
            sa.text("INSERT INTO permissions (key, description) VALUES (:k, :d) ON CONFLICT (key) DO UPDATE SET description = :d"),
            {"k": key, "d": desc},
        )
    for key, (name, desc, perms) in ROLES.items():
        conn.execute(
            sa.text(
                "INSERT INTO roles (key, name, description, is_system) VALUES (:k, :n, :d, true) "
                "ON CONFLICT (key) DO UPDATE SET name = :n, description = :d"
            ),
            {"k": key, "n": name, "d": desc},
        )
        conn.execute(
            sa.text("DELETE FROM role_permissions WHERE role_id = (SELECT id FROM roles WHERE key = :k)"), {"k": key}
        )
        for p in perms:
            conn.execute(
                sa.text(
                    "INSERT INTO role_permissions (role_id, permission_id) "
                    "SELECT r.id, p.id FROM roles r, permissions p WHERE r.key = :r AND p.key = :p"
                ),
                {"r": key, "p": p},
            )


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions; DELETE FROM roles; DELETE FROM permissions;")
