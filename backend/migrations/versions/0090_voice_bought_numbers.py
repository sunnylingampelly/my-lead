"""voice_bought_numbers: numbers bought inside Lead Orbit (Vobiz sub-account per workspace, in-app KYC, monthly
rent from the wallet), next to the business's own connected accounts.

Revision ID: 0090
Revises: 0089
Create Date: 2026-12-24 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0090'
down_revision: str | None = '0089'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('voice_connections', sa.Column('managed', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('voice_connections', sa.Column('kyc_status', sa.String(length=20), nullable=True))
    op.add_column('voice_connections', sa.Column('kyc_business_type', sa.String(length=20), nullable=True))
    op.add_column('voice_connections', sa.Column('kyc_checked_at', app.models.base.UTCDateTime(), nullable=True))
    op.add_column('voice_caller_ids', sa.Column('monthly_price', sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column('voice_caller_ids', sa.Column('currency', sa.String(length=3), nullable=True))
    op.add_column('voice_caller_ids', sa.Column('paid_until', app.models.base.UTCDateTime(), nullable=True))
    op.add_column('voice_caller_ids', sa.Column('renewal_failed_at', app.models.base.UTCDateTime(), nullable=True))
    op.create_index('ix_voice_caller_ids_paid_until', 'voice_caller_ids', ['paid_until'])


def downgrade() -> None:
    op.drop_index('ix_voice_caller_ids_paid_until', table_name='voice_caller_ids')
    for col in ('renewal_failed_at', 'paid_until', 'currency', 'monthly_price'):
        op.drop_column('voice_caller_ids', col)
    for col in ('kyc_checked_at', 'kyc_business_type', 'kyc_status', 'managed'):
        op.drop_column('voice_connections', col)
