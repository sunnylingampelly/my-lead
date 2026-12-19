"""agency_clients: client workspaces and their budgets, the Client role and the agency permissions.

Revision ID: 0080
Revises: 0079
Create Date: 2026-12-19 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0080'
down_revision: str | None = '0079'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_roles = sa.table("roles", sa.column("key"), sa.column("name"), sa.column("description"), sa.column("rank"),
                  sa.column("is_org_wide"))
_perms = sa.table("permissions", sa.column("key"), sa.column("description"))
_rp = sa.table("role_permissions", sa.column("role_key"), sa.column("permission_key"))

# Frozen copy of what this revision adds (app.core.permissions is the live source and is mirrored by sync_rbac).
CLIENT = {"key": "client", "name": "Client", "rank": 15, "is_org_wide": False,
          "description": "For agencies: the business owner of a client workspace. Sees and works their own leads, "
                         "contacts, deals, inbox, bookings and reports, and can download their own form and report "
                         "CSVs. No contact exports, settings, campaigns, automation, members or billing."}
CLIENT_PERMISSIONS = ("analytics.read", "app.read", "audience.read", "audience.write", "bookings.read", "chat.read",
                      "chat.reply", "crm.read", "crm.write", "forms.read", "lead_sources.read", "org.read",
                      "quotes.read", "quotes.write", "social.read", "social.reply", "whatsapp.read", "whatsapp.reply")
AGENCY_PERMISSIONS = {"agency.read": "View the agency's Clients dashboard (only the clients the person can open)",
                      "agency.manage": "Add clients and set client budgets"}


def upgrade() -> None:
    op.add_column('applications', sa.Column('kind', sa.String(length=10), nullable=False, server_default='own'))
    op.add_column('applications', sa.Column('client_company', sa.String(length=200), nullable=True))
    op.add_column('applications', sa.Column('client_contact_email', sa.String(length=320), nullable=True))
    op.add_column('applications', sa.Column('budget_monthly', sa.Numeric(14, 2), nullable=True))
    op.add_column('applications', sa.Column('budget_mode', sa.String(length=10), nullable=False,
                                            server_default='warn'))
    op.add_column('applications', sa.Column('budget_alert_month', sa.String(length=7), nullable=True))
    op.add_column('applications', sa.Column('budget_reached_month', sa.String(length=7), nullable=True))
    if op.get_context().as_sql:  # offline SQL: plain inserts (or run `python -m app.cli sync-rbac` afterwards)
        op.bulk_insert(_roles, [CLIENT])
        op.bulk_insert(_perms, [{"key": k, "description": v} for k, v in AGENCY_PERMISSIONS.items()])
        op.bulk_insert(_rp, [{"role_key": "client", "permission_key": p} for p in CLIENT_PERMISSIONS]
                       + [{"role_key": r, "permission_key": p} for r in ("owner", "admin") for p in AGENCY_PERMISSIONS]
                       + [{"role_key": "application_manager", "permission_key": "agency.read"}])
        return
    from app.core.rbac_sync import sync_rbac

    sync_rbac(op.get_bind())


def downgrade() -> None:
    # Client logins have no equivalent before this revision, and every older role sees more (a viewer reads
    # campaigns and automation and can use AI), so they lose access instead of being widened.
    op.execute("DELETE am FROM application_members am JOIN organization_members om "
               "ON om.organization_id = am.organization_id AND om.user_id = am.user_id "
               "WHERE om.role_key = 'client' OR am.role_key = 'client'")
    op.execute("DELETE FROM organization_members WHERE role_key = 'client'")
    op.execute("DELETE FROM invitations WHERE role_key = 'client'")
    op.execute("DELETE FROM role_permissions WHERE role_key = 'client' "
               "OR permission_key IN ('agency.read', 'agency.manage')")
    op.execute("DELETE FROM roles WHERE `key` = 'client'")
    op.execute("DELETE FROM permissions WHERE `key` IN ('agency.read', 'agency.manage')")
    op.drop_column('applications', 'budget_reached_month')
    op.drop_column('applications', 'budget_alert_month')
    op.drop_column('applications', 'budget_mode')
    op.drop_column('applications', 'budget_monthly')
    op.drop_column('applications', 'client_contact_email')
    op.drop_column('applications', 'client_company')
    op.drop_column('applications', 'kind')
