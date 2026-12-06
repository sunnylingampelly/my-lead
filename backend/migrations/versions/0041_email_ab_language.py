"""email subject A/B tests: the campaign's test settings and state, and each message's variant
(the chatbot's reply language fits the existing chat_bots.language column)

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-06 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0041'
down_revision: str | None = '0040'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('email_campaigns', sa.Column('ab_test', sa.JSON(), nullable=True))
    op.add_column('email_messages', sa.Column('ab_variant', sa.SmallInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column('email_messages', 'ab_variant')
    op.drop_column('email_campaigns', 'ab_test')
