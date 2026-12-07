"""calendar sync: Google Calendar connections per user, pending OAuth attempts, FreeBusy cache

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-06 20:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0044'
down_revision: str | None = '0043'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime


def upgrade() -> None:
    op.create_table(
        'calendar_connections',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=False),
        sa.Column('provider', sa.String(length=16), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('account_email', sa.String(length=320), nullable=True),
        sa.Column('refresh_token_encrypted', sa.Text(), nullable=True),
        sa.Column('access_token_encrypted', sa.Text(), nullable=True),
        sa.Column('access_token_expires_at', DT(), nullable=True),
        sa.Column('scopes', sa.String(length=1000), nullable=True),
        sa.Column('calendar_id', sa.String(length=255), nullable=False, server_default='primary'),
        sa.Column('calendar_name', sa.String(length=255), nullable=True),
        sa.Column('check_conflicts', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('last_error', sa.String(length=255), nullable=True),
        sa.Column('last_error_at', DT(), nullable=True),
        sa.Column('revoked_notified_at', DT(), nullable=True),
        sa.Column('connected_at', DT(), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('updated_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'provider', name='uq_calendar_connections_user_provider'),
    )

    op.create_table(
        'calendar_oauth_states',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=False),
        sa.Column('session_family_id', sa.String(length=36), nullable=False),
        sa.Column('browser_hash', sa.String(length=64), nullable=False),
        sa.Column('code_verifier_encrypted', sa.Text(), nullable=False),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('expires_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_calendar_oauth_states_expires', 'calendar_oauth_states', ['expires_at'])

    op.create_table(
        'calendar_busy_cache',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('connection_id', sa.String(length=36), nullable=False),
        sa.Column('range_start', DT(), nullable=False),
        sa.Column('range_end', DT(), nullable=False),
        sa.Column('busy', sa.JSON(), nullable=True),
        sa.Column('fetched_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['connection_id'], ['calendar_connections.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('connection_id', 'range_start', 'range_end', name='uq_calendar_busy_cache_key'),
    )
    op.create_index('ix_calendar_busy_cache_fetched', 'calendar_busy_cache', ['fetched_at'])


def downgrade() -> None:
    # Dropping a table drops its indexes (dropping them first fails where a foreign key needs them).
    for table in ('calendar_busy_cache', 'calendar_oauth_states', 'calendar_connections'):
        op.drop_table(table)
