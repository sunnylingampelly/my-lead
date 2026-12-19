"""agency_phases_2_to_4: client templates and reports, the agency brand and custom domains, client hand-overs,
and client status and rebilling settings on applications.

Revision ID: 0081
Revises: 0080
Create Date: 2026-12-19 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0081'
down_revision: str | None = '0080'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts() -> list[sa.Column]:
    return [sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
            sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False)]


def upgrade() -> None:
    op.add_column('applications', sa.Column('client_status', sa.String(length=10), nullable=False,
                                            server_default='active'))
    op.add_column('applications', sa.Column('markup_pct', sa.Numeric(6, 2), nullable=True))
    op.add_column('applications', sa.Column('retainer_amount', sa.Numeric(14, 2), nullable=True))

    op.create_table(
        'app_templates',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('description', sa.String(length=500), nullable=True),
        sa.Column('source_application_id', sa.String(length=36), nullable=True),
        sa.Column('schema_version', sa.Integer(), nullable=False),
        sa.Column('payload', app.models.base.JSONText(), nullable=False),
        sa.Column('summary', sa.JSON(), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        *_ts(),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE',
                                name='fk_app_templates_organization_id_organizations'),
        sa.ForeignKeyConstraint(['source_application_id'], ['applications.id'], ondelete='SET NULL',
                                name='fk_app_templates_source_application_id_applications'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL',
                                name='fk_app_templates_created_by_id_users'),
        sa.PrimaryKeyConstraint('id', name='pk_app_templates'),
    )
    op.create_index('ix_app_templates_org', 'app_templates', ['organization_id', 'created_at'])

    op.create_table(
        'client_reports',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('frequency', sa.String(length=10), nullable=False),
        sa.Column('recipient_user_ids', sa.JSON(), nullable=False),
        sa.Column('extra_emails', sa.JSON(), nullable=False),
        sa.Column('sections', sa.JSON(), nullable=False),
        sa.Column('ad_spend', sa.Numeric(12, 2), nullable=True),
        sa.Column('ad_spend_currency', sa.String(length=3), nullable=True),
        sa.Column('share_token_hash', sa.String(length=64), nullable=True),
        sa.Column('share_expires_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('last_sent_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('next_run_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        *_ts(),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE',
                                name='fk_client_reports_organization_id_organizations'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE',
                                name='fk_client_reports_application_id_applications'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL',
                                name='fk_client_reports_created_by_id_users'),
        sa.PrimaryKeyConstraint('id', name='pk_client_reports'),
        sa.UniqueConstraint('application_id', name='uq_client_reports_application_id'),
        sa.UniqueConstraint('share_token_hash', name='uq_client_reports_share_token_hash'),
    )
    op.create_index('ix_client_reports_next_run', 'client_reports', ['enabled', 'next_run_at'])

    op.create_table(
        'agency_brands',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=80), nullable=False),
        sa.Column('logo_url', sa.String(length=500), nullable=True),
        sa.Column('logo_dark_url', sa.String(length=500), nullable=True),
        sa.Column('favicon_url', sa.String(length=500), nullable=True),
        sa.Column('primary_color', sa.String(length=7), nullable=False),
        sa.Column('support_email', sa.String(length=320), nullable=True),
        sa.Column('support_url', sa.String(length=500), nullable=True),
        *_ts(),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE',
                                name='fk_agency_brands_organization_id_organizations'),
        sa.PrimaryKeyConstraint('id', name='pk_agency_brands'),
        sa.UniqueConstraint('organization_id', name='uq_agency_brands_organization_id'),
    )

    op.create_table(
        'agency_domains',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('domain', sa.String(length=253), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('verify_token', sa.String(length=48), nullable=False),
        sa.Column('verified_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('last_checked_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('error', sa.String(length=255), nullable=True),
        *_ts(),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE',
                                name='fk_agency_domains_organization_id_organizations'),
        sa.PrimaryKeyConstraint('id', name='pk_agency_domains'),
        sa.UniqueConstraint('domain', name='uq_agency_domains_domain'),
    )
    op.create_index('ix_agency_domains_org', 'agency_domains', ['organization_id'])

    op.create_table(
        'client_transfers',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('from_organization_id', sa.String(length=36), nullable=False),
        sa.Column('to_organization_id', sa.String(length=36), nullable=True),
        sa.Column('direction', sa.String(length=4), nullable=False),
        sa.Column('email', sa.String(length=320), nullable=False),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('expires_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('requested_by_id', sa.String(length=36), nullable=True),
        sa.Column('accepted_by_id', sa.String(length=36), nullable=True),
        sa.Column('completed_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('moved', sa.JSON(), nullable=False),
        *_ts(),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE',
                                name='fk_client_transfers_application_id_applications'),
        sa.ForeignKeyConstraint(['from_organization_id'], ['organizations.id'], ondelete='CASCADE',
                                name='fk_client_transfers_from_organization_id_organizations'),
        sa.ForeignKeyConstraint(['to_organization_id'], ['organizations.id'], ondelete='SET NULL',
                                name='fk_client_transfers_to_organization_id_organizations'),
        sa.ForeignKeyConstraint(['requested_by_id'], ['users.id'], ondelete='SET NULL',
                                name='fk_client_transfers_requested_by_id_users'),
        sa.ForeignKeyConstraint(['accepted_by_id'], ['users.id'], ondelete='SET NULL',
                                name='fk_client_transfers_accepted_by_id_users'),
        sa.PrimaryKeyConstraint('id', name='pk_client_transfers'),
        sa.UniqueConstraint('token_hash', name='uq_client_transfers_token_hash'),
    )
    op.create_index('ix_client_transfers_app', 'client_transfers', ['application_id', 'status'])


def downgrade() -> None:
    # Dropping a table drops its indexes (MariaDB refuses to drop one a foreign key still needs).
    op.drop_table('client_transfers')
    op.drop_table('agency_domains')
    op.drop_table('agency_brands')
    op.drop_table('client_reports')
    op.drop_table('app_templates')
    op.drop_column('applications', 'retainer_amount')
    op.drop_column('applications', 'markup_pct')
    op.drop_column('applications', 'client_status')
