"""quote_deal_rules: the per-application switch for moving deals from accepted quotes and confirmed payments.

Revision ID: 0060
Revises: 0059
Create Date: 2026-12-10 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0060'
down_revision: str | None = '0059'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('crm_quote_settings', sa.Column('auto_deal_rules', sa.Boolean(), nullable=False,
                                                  server_default=sa.true()))


def downgrade() -> None:
    op.drop_column('crm_quote_settings', 'auto_deal_rules')
