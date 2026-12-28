"""domains: domains bought inside Lead Orbit (Namecheap reseller, paid and auto-renewed from the wallet) and the
registrant details saved per organization.

Revision ID: 0091
Revises: 0090
Create Date: 2026-12-28 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0091'
down_revision: str | None = '0090'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'domains',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=True),
        sa.Column('name', sa.String(length=253), nullable=False),
        sa.Column('tld', sa.String(length=63), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('provider', sa.String(length=20), nullable=False),
        sa.Column('provider_ref', sa.String(length=40), nullable=True),
        sa.Column('years', sa.Integer(), nullable=False),
        sa.Column('registered_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('expires_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('auto_renew', sa.Boolean(), nullable=False),
        sa.Column('privacy', sa.Boolean(), nullable=False),
        sa.Column('locked', sa.Boolean(), nullable=False),
        sa.Column('premium', sa.Boolean(), nullable=False),
        sa.Column('renew_price', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('currency', sa.String(length=3), nullable=True),
        sa.Column('nameservers', sa.JSON(), nullable=False),
        sa.Column('records', sa.JSON(), nullable=True),
        sa.Column('last_reminder_days', sa.Integer(), nullable=True),
        sa.Column('renewal_failed_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('renewal_error', sa.String(length=255), nullable=True),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', name='uq_domains_name'),
    )
    op.create_index('ix_domains_organization_id', 'domains', ['organization_id'])
    op.create_index('ix_domains_app', 'domains', ['application_id', 'status'])
    op.create_index('ix_domains_expires', 'domains', ['status', 'expires_at'])
    op.create_table(
        'domain_contacts',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('first_name', sa.String(length=60), nullable=False),
        sa.Column('last_name', sa.String(length=60), nullable=False),
        sa.Column('organization', sa.String(length=120), nullable=True),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('phone', sa.String(length=30), nullable=False),
        sa.Column('address1', sa.String(length=120), nullable=False),
        sa.Column('address2', sa.String(length=120), nullable=True),
        sa.Column('city', sa.String(length=60), nullable=False),
        sa.Column('state', sa.String(length=60), nullable=False),
        sa.Column('postal_code', sa.String(length=16), nullable=False),
        sa.Column('country', sa.String(length=2), nullable=False),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('organization_id', name='uq_domain_contacts_org'),
    )


def downgrade() -> None:
    # Dropping a table drops its indexes (MariaDB refuses to drop an index a foreign key still needs).
    op.drop_table('domain_contacts')
    op.drop_table('domains')
