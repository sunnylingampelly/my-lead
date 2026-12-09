"""upi_autopay: UPI AutoPay mandates (Cashfree on-demand subscriptions) that top up the wallet for a Pro renewal
the wallet cannot cover and when the balance falls below a chosen level.

Revision ID: 0051
Revises: 0050
Create Date: 2026-12-09 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0051'
down_revision: str | None = '0050'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'payment_mandates',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('provider', sa.String(length=20), nullable=False),
        sa.Column('subscription_ref', sa.String(length=128), nullable=False),
        sa.Column('provider_id', sa.String(length=128), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('max_amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('auto_renew', sa.Boolean(), nullable=False),
        sa.Column('auto_recharge', sa.Boolean(), nullable=False),
        sa.Column('recharge_below', sa.Numeric(12, 2), nullable=True),
        sa.Column('recharge_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('activated_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('cancelled_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('last_charge_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('metadata', sa.JSON(), nullable=False),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('provider', 'subscription_ref', name='uq_payment_mandates_ref'),
    )
    op.create_index('ix_payment_mandates_org', 'payment_mandates', ['organization_id', 'status'])


def downgrade() -> None:
    op.drop_table('payment_mandates')
