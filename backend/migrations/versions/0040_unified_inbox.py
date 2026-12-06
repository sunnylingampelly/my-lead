"""unified inbox: inbound email intake, email threads in the inbox, reply tracking and stop-on-reply

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-06 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

import app.models.base

revision: str = '0040'
down_revision: str | None = '0039'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LONG = sa.Text().with_variant(mysql.LONGTEXT(), 'mysql')


def upgrade() -> None:
    op.add_column('email_messages', sa.Column('replied_at', app.models.base.UTCDateTime(), nullable=True))
    op.add_column('workflows', sa.Column('stop_on_reply', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table(
        'email_threads',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('contact_id', sa.String(length=36), nullable=True),
        sa.Column('subject', sa.String(length=255), nullable=False),
        sa.Column('from_email', sa.String(length=320), nullable=True),
        sa.Column('from_name', sa.String(length=200), nullable=True),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('assignee_id', sa.String(length=36), nullable=True),
        sa.Column('sender_id', sa.String(length=36), nullable=True),
        sa.Column('unread', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_message_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('last_message_preview', sa.String(length=200), nullable=True),
        sa.Column('closed_at', app.models.base.UTCDateTime(), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['assignee_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['sender_id'], ['email_senders.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_email_threads_app_status', 'email_threads', ['application_id', 'status', 'last_message_at'])
    op.create_index('ix_email_threads_app_updated', 'email_threads', ['application_id', 'updated_at'])
    op.create_index('ix_email_threads_contact', 'email_threads', ['contact_id'])
    op.create_index('ix_email_threads_assignee_id', 'email_threads', ['assignee_id'])
    op.create_table(
        'inbound_emails',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('provider', sa.String(length=20), nullable=False),
        sa.Column('provider_event_id', sa.String(length=255), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=True),
        sa.Column('application_id', sa.String(length=36), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=True),
        sa.Column('matched_by', sa.String(length=20), nullable=True),
        sa.Column('email_message_id', sa.String(length=36), nullable=True),
        sa.Column('contact_id', sa.String(length=36), nullable=True),
        sa.Column('thread_id', sa.String(length=36), nullable=True),
        sa.Column('from_email', sa.String(length=320), nullable=True),
        sa.Column('from_name', sa.String(length=200), nullable=True),
        sa.Column('recipients', sa.JSON(), nullable=False),
        sa.Column('subject', sa.String(length=500), nullable=True),
        sa.Column('message_id_header', sa.String(length=500), nullable=True),
        sa.Column('parsed', sa.JSON(), nullable=False),
        sa.Column('raw', LONG, nullable=True),
        sa.Column('error', sa.String(length=500), nullable=True),
        sa.Column('received_at', app.models.base.UTCDateTime(), nullable=False),
        sa.Column('processed_at', app.models.base.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['email_message_id'], ['email_messages.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['thread_id'], ['email_threads.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('provider', 'provider_event_id', name='uq_inbound_emails_provider_event'),
    )
    op.create_index('ix_inbound_emails_app_received', 'inbound_emails', ['application_id', 'received_at'])
    op.create_index('ix_inbound_emails_status', 'inbound_emails', ['status', 'received_at'])
    op.create_index('ix_inbound_emails_message_id', 'inbound_emails', ['message_id_header'])
    op.create_table(
        'email_thread_messages',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('thread_id', sa.String(length=36), nullable=False),
        sa.Column('direction', sa.String(length=3), nullable=False),
        sa.Column('from_email', sa.String(length=320), nullable=True),
        sa.Column('from_name', sa.String(length=200), nullable=True),
        sa.Column('to_email', sa.String(length=320), nullable=True),
        sa.Column('subject', sa.String(length=500), nullable=True),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('body_full', LONG, nullable=True),
        sa.Column('message_id_header', sa.String(length=500), nullable=True),
        sa.Column('email_message_id', sa.String(length=36), nullable=True),
        sa.Column('inbound_id', sa.String(length=36), nullable=True),
        sa.Column('author_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['thread_id'], ['email_threads.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['email_message_id'], ['email_messages.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['inbound_id'], ['inbound_emails.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['author_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_email_thread_messages_thread', 'email_thread_messages', ['thread_id', 'created_at'])


def downgrade() -> None:
    op.drop_table('email_thread_messages')
    op.drop_table('inbound_emails')
    op.drop_table('email_threads')
    op.drop_column('workflows', 'stop_on_reply')
    op.drop_column('email_messages', 'replied_at')
