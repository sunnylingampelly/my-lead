"""wallet_alerts: remember when the "wallet is empty" and "runs out soon" alerts were last sent.

Revision ID: 0077
Revises: 0076
Create Date: 2026-12-17 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0077'
down_revision: str | None = '0076'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('wallets', sa.Column('empty_notified_at', app.models.base.UTCDateTime(), nullable=True))
    op.add_column('wallets', sa.Column('runway_notified_at', app.models.base.UTCDateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('wallets', 'runway_notified_at')
    op.drop_column('wallets', 'empty_notified_at')
