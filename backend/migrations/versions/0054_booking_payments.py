"""booking_payments: a price on booking pages, paid by UPI after booking (a payment request linked to the booking
instead of a deal).

Revision ID: 0054
Revises: 0053
Create Date: 2026-12-09 23:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0054'
down_revision: str | None = '0053'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('booking_pages', sa.Column('price', sa.Numeric(precision=12, scale=2), nullable=True))
    op.alter_column('crm_payment_requests', 'deal_id', existing_type=sa.String(length=36), nullable=True)
    op.add_column('crm_payment_requests', sa.Column('booking_id', sa.String(length=36), nullable=True))
    op.create_foreign_key('fk_crm_payment_requests_booking', 'crm_payment_requests', 'bookings', ['booking_id'],
                          ['id'], ondelete='CASCADE')
    op.create_index('ix_crm_payment_requests_booking', 'crm_payment_requests', ['booking_id'])


def downgrade() -> None:
    op.drop_constraint('fk_crm_payment_requests_booking', 'crm_payment_requests', type_='foreignkey')
    op.drop_index('ix_crm_payment_requests_booking', table_name='crm_payment_requests')
    op.drop_column('crm_payment_requests', 'booking_id')
    op.execute("DELETE FROM crm_payment_requests WHERE deal_id IS NULL")
    op.alter_column('crm_payment_requests', 'deal_id', existing_type=sa.String(length=36), nullable=False)
    op.drop_column('booking_pages', 'price')
