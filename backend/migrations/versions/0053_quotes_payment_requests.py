"""quotes_payment_requests: quotations and UPI payment requests sent from deals, and per-application quote
settings (seller details, numbering, terms, UPI ID).

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-09 21:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0053'
down_revision: str | None = '0052'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime


def upgrade() -> None:
    op.create_table(
        'crm_quote_settings',
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('business_name', sa.String(length=200), nullable=True),
        sa.Column('address', sa.Text(), nullable=True),
        sa.Column('gstin', sa.String(length=15), nullable=True),
        sa.Column('email', sa.String(length=320), nullable=True),
        sa.Column('phone', sa.String(length=40), nullable=True),
        sa.Column('prefix', sa.String(length=12), nullable=False),
        sa.Column('next_number', sa.Integer(), nullable=False),
        sa.Column('validity_days', sa.Integer(), nullable=False),
        sa.Column('default_tax_pct', sa.Numeric(5, 2), nullable=False),
        sa.Column('terms', sa.Text(), nullable=True),
        sa.Column('upi_id', sa.String(length=100), nullable=True),
        sa.Column('payee_name', sa.String(length=100), nullable=True),
        sa.Column('updated_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('application_id'),
    )
    op.create_table(
        'crm_quotes',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('deal_id', sa.String(length=36), nullable=False),
        sa.Column('contact_id', sa.String(length=36), nullable=True),
        sa.Column('number', sa.String(length=30), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('items', sa.JSON(), nullable=False),
        sa.Column('subtotal', sa.Numeric(16, 2), nullable=False),
        sa.Column('discount_total', sa.Numeric(16, 2), nullable=False),
        sa.Column('tax_total', sa.Numeric(16, 2), nullable=False),
        sa.Column('total', sa.Numeric(16, 2), nullable=False),
        sa.Column('buyer', sa.JSON(), nullable=False),
        sa.Column('seller', sa.JSON(), nullable=False),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('terms', sa.Text(), nullable=True),
        sa.Column('valid_until', sa.Date(), nullable=True),
        sa.Column('token', sa.String(length=43), nullable=False),
        sa.Column('sent_at', DT(), nullable=True),
        sa.Column('viewed_at', DT(), nullable=True),
        sa.Column('accepted_at', DT(), nullable=True),
        sa.Column('accepted_by', sa.String(length=120), nullable=True),
        sa.Column('declined_at', DT(), nullable=True),
        sa.Column('decline_reason', sa.String(length=500), nullable=True),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('updated_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['deal_id'], ['crm_deals.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('application_id', 'number', name='uq_crm_quotes_app_number'),
        sa.UniqueConstraint('token', name='uq_crm_quotes_token'),
    )
    op.create_index('ix_crm_quotes_deal', 'crm_quotes', ['deal_id', 'created_at'])
    op.create_index('ix_crm_quotes_app_status', 'crm_quotes', ['application_id', 'status', 'created_at'])
    op.create_table(
        'crm_payment_requests',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('deal_id', sa.String(length=36), nullable=False),
        sa.Column('quote_id', sa.String(length=36), nullable=True),
        sa.Column('contact_id', sa.String(length=36), nullable=True),
        sa.Column('amount', sa.Numeric(16, 2), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('note', sa.String(length=200), nullable=True),
        sa.Column('upi_id', sa.String(length=100), nullable=False),
        sa.Column('payee_name', sa.String(length=100), nullable=True),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('token', sa.String(length=43), nullable=False),
        sa.Column('reference', sa.String(length=40), nullable=True),
        sa.Column('payer_name', sa.String(length=120), nullable=True),
        sa.Column('claimed_at', DT(), nullable=True),
        sa.Column('paid_at', DT(), nullable=True),
        sa.Column('confirmed_by_id', sa.String(length=36), nullable=True),
        sa.Column('sent_at', DT(), nullable=True),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('updated_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['deal_id'], ['crm_deals.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['quote_id'], ['crm_quotes.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['confirmed_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token', name='uq_crm_payment_requests_token'),
    )
    op.create_index('ix_crm_payment_requests_deal', 'crm_payment_requests', ['deal_id', 'created_at'])
    op.create_index('ix_crm_payment_requests_app_status', 'crm_payment_requests',
                    ['application_id', 'status', 'created_at'])


def downgrade() -> None:
    op.drop_table('crm_payment_requests')
    op.drop_table('crm_quotes')
    op.drop_table('crm_quote_settings')
