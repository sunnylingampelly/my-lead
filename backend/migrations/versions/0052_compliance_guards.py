"""compliance_guards: DPDP and TRAI guards. Contacts get the latest inquiry time (the 7-day TRAI follow-up window)
and minor / guardian consent fields; privacy_breaches is the 72-hour personal data breach register.

Revision ID: 0052
Revises: 0051
Create Date: 2026-12-09 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0052'
down_revision: str | None = '0051'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('contacts', sa.Column('inquiry_at', app.models.base.UTCDateTime(), nullable=True))
    op.add_column('contacts', sa.Column('is_minor', sa.Boolean(), server_default='0', nullable=False))
    op.add_column('contacts', sa.Column('guardian_email', sa.String(length=320), nullable=True))
    op.add_column('contacts', sa.Column('guardian_consent_at', app.models.base.UTCDateTime(), nullable=True))
    op.add_column('contacts', sa.Column('guardian_requested_at', app.models.base.UTCDateTime(), nullable=True))
    op.create_table(
        'privacy_breaches',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('detected_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('occurred_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('data_categories', sa.JSON(), nullable=False),
        sa.Column('people_affected', sa.Integer(), nullable=True),
        sa.Column('consequences', sa.Text(), nullable=True),
        sa.Column('measures', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('contained_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('board_notified_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('principals_notified_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('board_report_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('closed_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('reminders', sa.JSON(), nullable=False),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_privacy_breaches_app_status', 'privacy_breaches', ['application_id', 'status', 'detected_at'])


def downgrade() -> None:
    op.drop_table('privacy_breaches')
    op.drop_column('contacts', 'guardian_requested_at')
    op.drop_column('contacts', 'guardian_consent_at')
    op.drop_column('contacts', 'guardian_email')
    op.drop_column('contacts', 'is_minor')
    op.drop_column('contacts', 'inquiry_at')
