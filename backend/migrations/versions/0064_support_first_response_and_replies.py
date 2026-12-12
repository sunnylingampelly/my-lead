"""support_first_response_and_replies: when staff first answered a ticket, and staff saved replies.

Revision ID: 0064
Revises: 0063
Create Date: 2026-12-12 20:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0064'
down_revision: str | None = '0063'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('support_tickets', sa.Column('first_response_at', app.models.base.UTCDateTime(), nullable=True))
    op.create_table(
        'support_saved_replies',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('title', sa.String(80), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('created_by_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('support_saved_replies')
    op.drop_column('support_tickets', 'first_response_at')
