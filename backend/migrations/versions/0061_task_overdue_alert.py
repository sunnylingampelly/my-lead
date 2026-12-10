"""task_overdue_alert: remember when an assignee was told their task is overdue.

Revision ID: 0061
Revises: 0060
Create Date: 2026-12-10 13:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0061'
down_revision: str | None = '0060'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('crm_tasks', sa.Column('overdue_notified_at', app.models.base.UTCDateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('crm_tasks', 'overdue_notified_at')
