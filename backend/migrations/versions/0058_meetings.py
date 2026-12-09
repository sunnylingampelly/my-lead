"""meetings: Lead Orbit Meet rooms (peer-to-peer browser video, one per booking or started by hand) and who joined.

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-10 20:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0058'
down_revision: str | None = '0057'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime


def upgrade() -> None:
    op.create_table(
        'meetings',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('token', sa.String(length=43), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('booking_id', sa.String(length=36), nullable=True),
        sa.Column('contact_id', sa.String(length=36), nullable=True),
        sa.Column('host_id', sa.String(length=36), nullable=True),
        sa.Column('guest_name', sa.String(length=160), nullable=True),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('scheduled_start', DT(), nullable=True),
        sa.Column('scheduled_end', DT(), nullable=True),
        sa.Column('started_at', DT(), nullable=True),
        sa.Column('ended_at', DT(), nullable=True),
        sa.Column('host_joined_at', DT(), nullable=True),
        sa.Column('guest_joined_at', DT(), nullable=True),
        sa.Column('together_seconds', sa.Integer(), nullable=False),
        sa.Column('no_show', sa.String(length=8), nullable=True),
        sa.Column('guest_waiting_notified_at', DT(), nullable=True),
        sa.Column('created_by_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('updated_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['booking_id'], ['bookings.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['host_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token', name='uq_meetings_token'),
        sa.UniqueConstraint('booking_id', name='uq_meetings_booking'),
    )
    op.create_index('ix_meetings_app_start', 'meetings', ['application_id', 'scheduled_start'])
    op.create_index('ix_meetings_status_start', 'meetings', ['status', 'scheduled_start'])
    op.create_table(
        'meeting_participants',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('meeting_id', sa.String(length=36), nullable=False),
        sa.Column('role', sa.String(length=8), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=True),
        sa.Column('name', sa.String(length=160), nullable=False),
        sa.Column('joined_at', DT(), nullable=True),
        sa.Column('left_at', DT(), nullable=True),
        sa.Column('seconds', sa.Integer(), nullable=False),
        sa.Column('connection', sa.JSON(), nullable=False),
        sa.Column('user_agent', sa.String(length=300), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['meeting_id'], ['meetings.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_meeting_participants_meeting', 'meeting_participants', ['meeting_id', 'joined_at'])


def downgrade() -> None:
    op.drop_table('meeting_participants')
    op.drop_table('meetings')
