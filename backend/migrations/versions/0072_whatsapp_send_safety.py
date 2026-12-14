"""whatsapp_send_safety: an idempotency key on WhatsApp messages (an automation step never sends twice).

Revision ID: 0072
Revises: 0071
Create Date: 2026-12-13 19:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0072'
down_revision: str | None = '0071'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('wa_messages', sa.Column('idempotency_key', sa.String(100), nullable=True))
    op.create_unique_constraint('uq_wa_messages_idempotency_key', 'wa_messages', ['idempotency_key'])


def downgrade() -> None:
    op.drop_constraint('uq_wa_messages_idempotency_key', 'wa_messages', type_='unique')
    op.drop_column('wa_messages', 'idempotency_key')
