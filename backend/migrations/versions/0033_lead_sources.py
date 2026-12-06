"""lead sources: inbound lead webhooks (JustDial, IndiaMART, Google Ads, Zapier...) and their delivery log

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-05 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0033'
down_revision: str | None = '0032'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, app.models.base.UTCDateTime(), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        'lead_sources',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('public_key', sa.String(length=48), nullable=False),
        sa.Column('verify_key', sa.String(length=100), nullable=True),
        sa.Column('field_mapping', sa.JSON(), nullable=False),
        sa.Column('tag_ids', sa.JSON(), nullable=False),
        sa.Column('owner_id', sa.String(length=36), nullable=True),
        sa.Column('notify_user_ids', sa.JSON(), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        _ts('last_received_at', True),
        sa.Column('received_count', sa.Integer(), nullable=False),
        sa.Column('error_count', sa.Integer(), nullable=False),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        _ts('created_at'),
        _ts('updated_at'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'],
                                name=op.f('fk_lead_sources_application_id_applications'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'],
                                name=op.f('fk_lead_sources_created_by_id_users'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name=op.f('fk_lead_sources_organization_id_organizations'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id'],
                                name=op.f('fk_lead_sources_owner_id_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_lead_sources')),
        sa.UniqueConstraint('public_key', name='uq_lead_sources_public_key'),
    )
    op.create_index('ix_lead_sources_app_created', 'lead_sources', ['application_id', 'created_at'], unique=False)

    op.create_table(
        'lead_source_deliveries',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('source_id', sa.String(length=36), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('message', sa.String(length=500), nullable=True),
        sa.Column('outcome', sa.String(length=12), nullable=True),
        sa.Column('is_test', sa.Boolean(), nullable=False),
        sa.Column('payload', app.models.base.JSONText(), nullable=True),
        sa.Column('contact_id', sa.String(length=36), nullable=True),
        sa.Column('ip_hash', sa.String(length=64), nullable=True),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        _ts('created_at'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'],
                                name=op.f('fk_lead_source_deliveries_application_id_applications'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'],
                                name=op.f('fk_lead_source_deliveries_contact_id_contacts'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name=op.f('fk_lead_source_deliveries_organization_id_organizations'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_id'], ['lead_sources.id'],
                                name=op.f('fk_lead_source_deliveries_source_id_lead_sources'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_lead_source_deliveries')),
    )
    op.create_index('ix_lead_source_deliveries_source_created', 'lead_source_deliveries',
                    ['source_id', 'created_at'], unique=False)


def downgrade() -> None:
    # Indexes go with their tables (MariaDB refuses to drop one a foreign key still needs).
    op.drop_table('lead_source_deliveries')
    op.drop_table('lead_sources')
