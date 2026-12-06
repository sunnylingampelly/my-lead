"""web push: per-user push alert categories and the browsers/devices subscribed to push notifications

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-06 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0036'
down_revision: str | None = '0035'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # {"leads": true, "chat": false, ...}; a missing category (or NULL) means on, like email_alert_prefs.
    op.add_column('users', sa.Column('push_alert_prefs', sa.JSON(), nullable=True))
    op.create_table(
        'web_push_subscriptions',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=False),
        sa.Column('endpoint_hash', sa.String(length=64), nullable=False),
        sa.Column('endpoint', sa.String(length=1024), nullable=False),
        sa.Column('p256dh', sa.String(length=255), nullable=False),
        sa.Column('auth', sa.String(length=64), nullable=False),
        sa.Column('user_agent', sa.String(length=255), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('last_success_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('failure_count', sa.Integer(), nullable=False, server_default='0'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('endpoint_hash', name='uq_web_push_subscriptions_endpoint_hash'),
    )
    op.create_index('ix_web_push_subscriptions_user', 'web_push_subscriptions', ['user_id'])


def downgrade() -> None:
    op.drop_table('web_push_subscriptions')
    op.drop_column('users', 'push_alert_prefs')
