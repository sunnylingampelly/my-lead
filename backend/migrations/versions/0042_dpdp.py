"""dpdp: consent ledger, privacy notice settings, data-principal requests, Manage my data verifications,
retention notices

Revision ID: 0042
Revises: 0041
Create Date: 2026-12-06 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0042'
down_revision: str | None = '0041'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime


def _tenant() -> list:
    return [
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    ]


def upgrade() -> None:
    op.create_table(
        'consent_events',
        sa.Column('id', sa.String(length=36), nullable=False),
        *_tenant(),
        sa.Column('contact_id', sa.String(length=36), nullable=True),
        sa.Column('subject_ref', sa.String(length=64), nullable=True),
        sa.Column('purpose', sa.String(length=40), nullable=False),
        sa.Column('action', sa.String(length=12), nullable=False),
        sa.Column('source', sa.String(length=30), nullable=False),
        sa.Column('source_ref', sa.String(length=64), nullable=True),
        sa.Column('source_label', sa.String(length=255), nullable=True),
        sa.Column('notice_version', sa.String(length=40), nullable=True),
        sa.Column('consent_text', sa.Text(), nullable=True),
        sa.Column('ip_hash', sa.String(length=64), nullable=True),
        sa.Column('user_agent', sa.String(length=120), nullable=True),
        sa.Column('actor_type', sa.String(length=10), nullable=False),
        sa.Column('actor_user_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_consent_events_contact', 'consent_events', ['contact_id', 'created_at'])
    op.create_index('ix_consent_events_app_created', 'consent_events', ['application_id', 'created_at'])
    op.create_index('ix_consent_events_subject', 'consent_events', ['subject_ref'])

    op.create_table(
        'privacy_settings',
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('public_key', sa.String(length=24), nullable=False),
        sa.Column('notice_url', sa.String(length=500), nullable=True),
        sa.Column('notice_text', sa.Text(), nullable=True),
        sa.Column('notice_version', sa.String(length=40), nullable=False, server_default='1'),
        sa.Column('contact_name', sa.String(length=120), nullable=True),
        sa.Column('contact_email', sa.String(length=320), nullable=True),
        sa.Column('request_due_days', sa.Integer(), nullable=False, server_default='90'),
        sa.Column('retention_enabled', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('retention_months', sa.Integer(), nullable=False, server_default='24'),
        sa.Column('updated_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('updated_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('application_id'),
        sa.UniqueConstraint('public_key', name='uq_privacy_settings_public_key'),
    )

    op.create_table(
        'privacy_requests',
        sa.Column('id', sa.String(length=36), nullable=False),
        *_tenant(),
        sa.Column('contact_id', sa.String(length=36), nullable=True),
        sa.Column('subject_label', sa.String(length=120), nullable=True),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('source', sa.String(length=12), nullable=False),
        sa.Column('message', sa.Text(), nullable=True),
        sa.Column('resolution_note', sa.Text(), nullable=True),
        sa.Column('due_at', DT(), nullable=False),
        sa.Column('resolved_at', DT(), nullable=True),
        sa.Column('handled_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('updated_at', DT(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_privacy_requests_app_status', 'privacy_requests', ['application_id', 'status', 'due_at'])
    op.create_index('ix_privacy_requests_contact', 'privacy_requests', ['contact_id'])

    op.create_table(
        'privacy_request_events',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('request_id', sa.String(length=36), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('action', sa.String(length=30), nullable=False),
        sa.Column('note', sa.String(length=1000), nullable=True),
        sa.Column('actor_type', sa.String(length=10), nullable=False),
        sa.Column('actor_user_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['request_id'], ['privacy_requests.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_privacy_request_events_request', 'privacy_request_events', ['request_id', 'created_at'])

    op.create_table(
        'privacy_verifications',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('contact_id', sa.String(length=36), nullable=True),
        sa.Column('code_hash', sa.String(length=64), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('expires_at', DT(), nullable=False),
        sa.Column('verified_at', DT(), nullable=True),
        sa.Column('session_hash', sa.String(length=64), nullable=True),
        sa.Column('session_expires_at', DT(), nullable=True),
        sa.Column('ip_hash', sa.String(length=64), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('session_hash', name='uq_privacy_verifications_session'),
    )
    op.create_index('ix_privacy_verifications_app_created', 'privacy_verifications', ['application_id', 'created_at'])

    op.create_table(
        'retention_notices',
        sa.Column('id', sa.String(length=36), nullable=False),
        *_tenant(),
        sa.Column('contact_id', sa.String(length=36), nullable=False),
        sa.Column('notified_at', DT(), nullable=False),
        sa.Column('erase_after', DT(), nullable=False),
        sa.Column('activity_at', DT(), nullable=True),
        sa.Column('delivered', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('contact_id', name='uq_retention_notices_contact'),
    )


def downgrade() -> None:
    # Dropping a table drops its indexes (dropping them first fails where a foreign key needs them).
    for table in ('retention_notices', 'privacy_verifications', 'privacy_request_events', 'privacy_requests',
                  'privacy_settings', 'consent_events'):
        op.drop_table(table)
