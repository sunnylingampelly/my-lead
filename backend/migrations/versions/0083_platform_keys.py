"""platform_secrets: platform keys (OpenRouter, payments, voice...) a super admin sets from the admin console.

Revision ID: 0083
Revises: 0082
Create Date: 2026-12-20 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0083'
down_revision: str | None = '0082'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'platform_secrets',
        sa.Column('name', sa.String(64), primary_key=True),
        sa.Column('value_enc', sa.Text(), nullable=False),
        sa.Column('hint', sa.String(80), nullable=True),
        sa.Column('updated_by_user_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('platform_secrets')
