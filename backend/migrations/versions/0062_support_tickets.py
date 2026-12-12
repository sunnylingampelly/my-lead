"""support_tickets: Help and support tickets raised from the app, their messages and attachments.

Revision ID: 0062
Revises: 0061
Create Date: 2026-12-12 09:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0062'
down_revision: str | None = '0061'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'support_tickets',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('number', sa.Integer(), nullable=False),
        sa.Column('organization_id', sa.String(36), sa.ForeignKey('organizations.id', ondelete='SET NULL'),
                  nullable=True),
        sa.Column('application_id', sa.String(36), sa.ForeignKey('applications.id', ondelete='SET NULL'),
                  nullable=True),
        sa.Column('user_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('requester_name', sa.String(160), nullable=True),
        sa.Column('requester_email', sa.String(320), nullable=False),
        sa.Column('category', sa.String(40), nullable=False),
        sa.Column('subject', sa.String(200), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='open'),
        sa.Column('priority', sa.String(10), nullable=False, server_default='normal'),
        sa.Column('assigned_to_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('page_url', sa.String(500), nullable=True),
        sa.Column('user_agent', sa.String(300), nullable=True),
        sa.Column('last_activity_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('customer_unread', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('staff_unread', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('resolved_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
        sa.UniqueConstraint('number', name='uq_support_tickets_number'),
    )
    op.create_index('ix_support_tickets_organization_id', 'support_tickets', ['organization_id'])
    op.create_index('ix_support_tickets_status_activity', 'support_tickets', ['status', 'last_activity_at'])
    op.create_index('ix_support_tickets_user', 'support_tickets', ['user_id', 'last_activity_at'])
    op.create_table(
        'support_messages',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('ticket_id', sa.String(36), sa.ForeignKey('support_tickets.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('author_id', sa.String(36), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('author_role', sa.String(10), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('internal', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
    )
    op.create_index('ix_support_messages_ticket_id', 'support_messages', ['ticket_id'])
    op.create_table(
        'support_attachments',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('ticket_id', sa.String(36), sa.ForeignKey('support_tickets.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('message_id', sa.String(36), sa.ForeignKey('support_messages.id', ondelete='CASCADE'),
                  nullable=True),
        sa.Column('filename', sa.String(200), nullable=False),
        sa.Column('content_type', sa.String(100), nullable=False),
        sa.Column('size', sa.Integer(), nullable=False),
        sa.Column('storage_key', sa.String(300), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
    )
    op.create_index('ix_support_attachments_ticket_id', 'support_attachments', ['ticket_id'])


def downgrade() -> None:
    # Dropping a table drops its indexes (MariaDB won't drop an index a foreign key still needs on its own).
    op.drop_table('support_attachments')
    op.drop_table('support_messages')
    op.drop_table('support_tickets')
