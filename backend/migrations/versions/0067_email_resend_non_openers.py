"""email_resend_non_openers: a campaign can resend itself to people who didn't open it, after a delay.

Revision ID: 0067
Revises: 0066
Create Date: 2026-12-13 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0067'
down_revision: str | None = '0066'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('email_campaigns', sa.Column('resend', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('email_campaigns', 'resend')
