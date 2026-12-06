"""booking pages: appointment scheduling pages (hosts, weekly availability, overrides, rules) and bookings

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-06 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0038'
down_revision: str | None = '0037'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, app.models.base.UTCDateTime(), nullable=nullable)


def _tenant(table: str) -> list:
    return [
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'],
                                name=op.f(f'fk_{table}_application_id_applications'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name=op.f(f'fk_{table}_organization_id_organizations'), ondelete='CASCADE'),
    ]


def upgrade() -> None:
    op.create_table(
        'booking_pages',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('public_id', sa.String(length=24), nullable=False),
        sa.Column('slug', sa.String(length=80), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('duration_minutes', sa.Integer(), nullable=False),
        sa.Column('slot_interval_minutes', sa.Integer(), nullable=True),
        sa.Column('location_type', sa.String(length=12), nullable=False),
        sa.Column('location_value', sa.String(length=500), nullable=True),
        sa.Column('host_ids', sa.JSON(), nullable=False),
        sa.Column('rr_cursor', sa.Integer(), nullable=False),
        sa.Column('availability', sa.JSON(), nullable=False),
        sa.Column('overrides', sa.JSON(), nullable=False),
        sa.Column('buffer_before_minutes', sa.Integer(), nullable=False),
        sa.Column('buffer_after_minutes', sa.Integer(), nullable=False),
        sa.Column('min_notice_minutes', sa.Integer(), nullable=False),
        sa.Column('max_days_ahead', sa.Integer(), nullable=False),
        sa.Column('max_per_day', sa.Integer(), nullable=True),
        sa.Column('questions', sa.JSON(), nullable=False),
        sa.Column('confirmation_message', sa.Text(), nullable=True),
        sa.Column('color', sa.String(length=7), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        _ts('last_booked_at', True),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        *_tenant('booking_pages'),
        _ts('created_at'),
        _ts('updated_at'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'],
                                name=op.f('fk_booking_pages_created_by_id_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_booking_pages')),
        sa.UniqueConstraint('public_id', name='uq_booking_pages_public_id'),
        sa.UniqueConstraint('slug', name='uq_booking_pages_slug'),
    )
    op.create_index('ix_booking_pages_app_created', 'booking_pages', ['application_id', 'created_at'], unique=False)

    op.create_table(
        'bookings',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('page_id', sa.String(length=36), nullable=False),
        sa.Column('contact_id', sa.String(length=36), nullable=True),
        sa.Column('host_id', sa.String(length=36), nullable=True),
        _ts('start_at'),
        _ts('end_at'),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('slot_key', sa.String(length=80), nullable=True),
        sa.Column('name', sa.String(length=160), nullable=False),
        sa.Column('email', sa.String(length=320), nullable=True),
        sa.Column('phone', sa.String(length=32), nullable=True),
        sa.Column('answers', sa.JSON(), nullable=False),
        sa.Column('visitor_timezone', sa.String(length=64), nullable=True),
        sa.Column('manage_token', sa.String(length=64), nullable=False),
        sa.Column('rescheduled_from_id', sa.String(length=36), nullable=True),
        sa.Column('rescheduled_to_id', sa.String(length=36), nullable=True),
        _ts('cancelled_at', True),
        sa.Column('cancel_reason', sa.String(length=500), nullable=True),
        sa.Column('cancelled_by', sa.String(length=12), nullable=True),
        sa.Column('task_id', sa.String(length=36), nullable=True),
        _ts('reminder_24h_sent_at', True),
        _ts('reminder_1h_sent_at', True),
        sa.Column('page_url', sa.String(length=1000), nullable=True),
        sa.Column('ip_hash', sa.String(length=64), nullable=True),
        sa.Column('external_refs', sa.JSON(), nullable=False),
        *_tenant('bookings'),
        _ts('created_at'),
        _ts('updated_at'),
        sa.ForeignKeyConstraint(['page_id'], ['booking_pages.id'],
                                name=op.f('fk_bookings_page_id_booking_pages'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'],
                                name=op.f('fk_bookings_contact_id_contacts'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['host_id'], ['users.id'], name=op.f('fk_bookings_host_id_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_bookings')),
        sa.UniqueConstraint('slot_key', name='uq_bookings_slot_key'),
        sa.UniqueConstraint('manage_token', name='uq_bookings_manage_token'),
    )
    op.create_index('ix_bookings_app_start', 'bookings', ['application_id', 'start_at'], unique=False)
    op.create_index('ix_bookings_host_start', 'bookings', ['host_id', 'start_at'], unique=False)
    op.create_index('ix_bookings_page_start', 'bookings', ['page_id', 'start_at'], unique=False)
    op.create_index('ix_bookings_contact', 'bookings', ['contact_id'], unique=False)
    op.create_index('ix_bookings_status_start', 'bookings', ['status', 'start_at'], unique=False)


def downgrade() -> None:
    op.drop_table('bookings')
    op.drop_table('booking_pages')
