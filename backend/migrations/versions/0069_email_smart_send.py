"""email_smart_send: send each recipient a campaign at the hour they usually open email (within 24 hours).

Revision ID: 0069
Revises: 0068
Create Date: 2026-12-13 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0069'
down_revision: str | None = '0068'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('email_campaigns', sa.Column('smart_send', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('email_campaigns', 'smart_send')
