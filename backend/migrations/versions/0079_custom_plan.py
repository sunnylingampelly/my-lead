"""custom_plan: the items of a Custom plan, and a smaller one scheduled for the end of the period.

Revision ID: 0079
Revises: 0078
Create Date: 2026-12-18 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0079'
down_revision: str | None = '0078'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('subscriptions', sa.Column('custom_items', sa.JSON(), nullable=True))
    op.add_column('subscriptions', sa.Column('scheduled_items', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('subscriptions', 'scheduled_items')
    op.drop_column('subscriptions', 'custom_items')
