"""email_alert_prefs: per-user email alert categories and a throttle log for alert emails

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-05 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0032'
down_revision: str | None = '0031'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # {"leads": true, "tasks": false, ...}; a missing category (or NULL) means on.
    op.add_column('users', sa.Column('email_alert_prefs', sa.JSON(), nullable=True))
    # One row per user and alert target (type + link): when the last email for it went out. No foreign key on
    # purpose: written after commit from its own session, it must never wait on a lock held on the user row.
    op.create_table(
        'email_alert_sends',
        sa.Column('user_id', sa.String(length=36), nullable=False),
        sa.Column('alert_key', sa.String(length=64), nullable=False),
        sa.Column('type', sa.String(length=40), nullable=False),
        sa.Column('sent_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('user_id', 'alert_key'),
    )
    op.create_index('ix_email_alert_sends_user_type_sent', 'email_alert_sends', ['user_id', 'type', 'sent_at'])


def downgrade() -> None:
    op.drop_index('ix_email_alert_sends_user_type_sent', table_name='email_alert_sends')
    op.drop_table('email_alert_sends')
    op.drop_column('users', 'email_alert_prefs')
