"""referrals: each organization's referral code, and who referred whom (wallet credit for both sides once the new
business's first top-up is paid and not refunded).

Revision ID: 0088
Revises: 0087
Create Date: 2026-12-23 16:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0088'
down_revision: str | None = '0087'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('organizations', sa.Column('referral_code', sa.String(16), nullable=True))
    op.create_unique_constraint('uq_organizations_referral_code', 'organizations', ['referral_code'])
    op.create_table(
        'referrals',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('referrer_organization_id', sa.String(length=36), nullable=False),
        sa.Column('referred_organization_id', sa.String(length=36), nullable=False),
        sa.Column('referred_user_id', sa.String(length=36), nullable=True),
        sa.Column('code', sa.String(length=16), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('qualifying_payment_id', sa.String(length=36), nullable=True),
        sa.Column('qualified_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('reward_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('rewarded_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('void_reason', sa.String(length=160), nullable=True),
        sa.Column('referrer_reward', sa.Numeric(14, 2), nullable=True),
        sa.Column('referrer_currency', sa.String(length=3), nullable=True),
        sa.Column('friend_reward', sa.Numeric(14, 2), nullable=True),
        sa.Column('friend_currency', sa.String(length=3), nullable=True),
        sa.Column('checks', sa.JSON(), nullable=True),
        sa.Column('reviewed_by_id', sa.String(length=36), nullable=True),
        sa.Column('reviewed_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['referrer_organization_id'], ['organizations.id'], ondelete='CASCADE',
                                name='fk_referrals_referrer_organization_id_organizations'),
        sa.ForeignKeyConstraint(['referred_organization_id'], ['organizations.id'], ondelete='CASCADE',
                                name='fk_referrals_referred_organization_id_organizations'),
        sa.ForeignKeyConstraint(['referred_user_id'], ['users.id'], ondelete='SET NULL',
                                name='fk_referrals_referred_user_id_users'),
        sa.ForeignKeyConstraint(['reviewed_by_id'], ['users.id'], ondelete='SET NULL',
                                name='fk_referrals_reviewed_by_id_users'),
        sa.ForeignKeyConstraint(['qualifying_payment_id'], ['payments.id'], ondelete='SET NULL',
                                name='fk_referrals_qualifying_payment_id_payments'),
        sa.PrimaryKeyConstraint('id', name='pk_referrals'),
        sa.UniqueConstraint('referred_organization_id', name='uq_referrals_referred_organization_id'),
    )
    op.create_index('ix_referrals_referrer', 'referrals', ['referrer_organization_id', 'status'])
    op.create_index('ix_referrals_due', 'referrals', ['status', 'reward_at'])


def downgrade() -> None:
    op.drop_table('referrals')  # its indexes go with it (MariaDB won't drop one a foreign key still uses)
    op.drop_constraint('uq_organizations_referral_code', 'organizations', type_='unique')
    op.drop_column('organizations', 'referral_code')
