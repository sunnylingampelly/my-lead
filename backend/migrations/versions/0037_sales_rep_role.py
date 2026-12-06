"""sales rep role: an app-scoped role that sees only the CRM records it owns or is assigned

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-06 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0037'
down_revision: str | None = '0036'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_roles = sa.table("roles", sa.column("key"), sa.column("name"), sa.column("description"), sa.column("rank"),
                  sa.column("is_org_wide"))
_rp = sa.table("role_permissions", sa.column("role_key"), sa.column("permission_key"))

# Frozen copy of the role as shipped in this revision (app.core.permissions is the live source of truth and is
# mirrored by sync_rbac below when the migration runs against a database).
SALES_REP = {
    "key": "sales_rep",
    "name": "Sales rep",
    "description": "Works only the contacts, deals, tasks and chats they own or are assigned. "
                   "No exports, imports, campaigns or settings.",
    "rank": 25,
    "is_org_wide": False,
}
SALES_REP_PERMISSIONS = ("ai.use", "app.read", "audience.read", "audience.write", "chat.read", "chat.reply",
                         "crm.read", "crm.write", "org.read")


def upgrade() -> None:
    if op.get_context().as_sql:  # offline SQL: plain inserts (or run `python -m app.cli sync-rbac` afterwards)
        op.bulk_insert(_roles, [SALES_REP])
        op.bulk_insert(_rp, [{"role_key": "sales_rep", "permission_key": p} for p in SALES_REP_PERMISSIONS])
        return
    from app.core.rbac_sync import sync_rbac

    sync_rbac(op.get_bind())


def downgrade() -> None:
    # Sales reps become viewers (read-only, but every record) rather than losing access or breaking the foreign keys.
    op.execute("UPDATE application_members SET role_key = 'viewer' WHERE role_key = 'sales_rep'")
    op.execute("UPDATE organization_members SET role_key = 'viewer' WHERE role_key = 'sales_rep'")
    op.execute("UPDATE invitations SET role_key = 'viewer' WHERE role_key = 'sales_rep'")
    op.execute("DELETE FROM role_permissions WHERE role_key = 'sales_rep'")
    op.execute("DELETE FROM roles WHERE `key` = 'sales_rep'")
