"""indiamart pull: pull leads with the IndiaMART Lead Manager CRM key, and portal lead ids for dedupe

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-06 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0039'
down_revision: str | None = '0038'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('lead_sources', sa.Column('pull_key_encrypted', sa.String(length=500), nullable=True))
    op.add_column('lead_sources', sa.Column('pull_key_hint', sa.String(length=8), nullable=True))
    op.add_column('lead_sources', sa.Column('pull_enabled', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('lead_sources', sa.Column('pull_status', sa.String(length=20), nullable=True))
    op.add_column('lead_sources', sa.Column('pull_error', sa.String(length=500), nullable=True))
    op.add_column('lead_sources', sa.Column('pull_cursor', app.models.base.UTCDateTime(), nullable=True))
    op.add_column('lead_sources', sa.Column('last_pulled_at', app.models.base.UTCDateTime(), nullable=True))
    op.add_column('lead_sources', sa.Column('next_pull_at', app.models.base.UTCDateTime(), nullable=True))
    op.add_column('lead_sources', sa.Column('pull_auth_failures', sa.Integer(), nullable=False, server_default='0'))
    op.create_index('ix_lead_sources_pull_due', 'lead_sources', ['pull_enabled', 'next_pull_at'])
    op.create_table(
        'lead_source_external_ids',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('source_id', sa.String(length=36), nullable=False),
        sa.Column('external_id', sa.String(length=64), nullable=False),
        sa.Column('via', sa.String(length=8), nullable=False),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_id'], ['lead_sources.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_id', 'external_id', name='uq_lead_source_external_ids_source_ext'),
    )


def downgrade() -> None:
    op.drop_table('lead_source_external_ids')
    op.drop_index('ix_lead_sources_pull_due', table_name='lead_sources')
    for col in ('pull_auth_failures', 'next_pull_at', 'last_pulled_at', 'pull_cursor', 'pull_error', 'pull_status',
                'pull_enabled', 'pull_key_hint', 'pull_key_encrypted'):
        op.drop_column('lead_sources', col)
