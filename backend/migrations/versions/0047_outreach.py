"""outreach: cold email sequences for prospects, sent only from the customer's own mailboxes (SMTP + IMAP with an
app password): mailboxes (encrypted credentials, caps, warm-up), sequences, enrollments, the sent-message ledger
(unique per enrollment and step), replies / bounces read over IMAP, the compliance acknowledgement, and inbox
threads that answer from the customer's mailbox.

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-07 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0047'
down_revision: str | None = '0046'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime
JT = app.models.base.JSONText
ID = sa.String(length=36)


def _tenant(table: str) -> list:
    return [
        sa.Column('organization_id', ID, nullable=False),
        sa.Column('application_id', ID, nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name=op.f(f'fk_{table}_organization_id_organizations'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'],
                                name=op.f(f'fk_{table}_application_id_applications'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f(f'pk_{table}')),
    ]


def _fk(table: str, col: str, ref: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([col], [f'{ref}.id'], name=op.f(f'fk_{table}_{col}_{ref}'), ondelete=ondelete)


def _stamps() -> list:
    return [sa.Column('created_at', DT(), nullable=False), sa.Column('updated_at', DT(), nullable=False)]


def upgrade() -> None:
    t = 'outreach_mailboxes'
    op.create_table(
        t,
        sa.Column('id', ID, nullable=False),
        sa.Column('email', sa.String(length=254), nullable=False),
        sa.Column('from_name', sa.String(length=120), nullable=False),
        sa.Column('provider', sa.String(length=20), nullable=False),
        sa.Column('smtp_host', sa.String(length=253), nullable=False),
        sa.Column('smtp_port', sa.Integer(), nullable=False),
        sa.Column('smtp_security', sa.String(length=8), nullable=False),
        sa.Column('imap_host', sa.String(length=253), nullable=False),
        sa.Column('imap_port', sa.Integer(), nullable=False),
        sa.Column('imap_security', sa.String(length=8), nullable=False),
        sa.Column('username', sa.String(length=254), nullable=False),
        sa.Column('password_enc', sa.Text(), nullable=False),
        sa.Column('daily_cap', sa.Integer(), nullable=False),
        sa.Column('warmup', sa.Boolean(), nullable=False),
        sa.Column('warmup_started_at', DT(), nullable=True),
        sa.Column('min_delay_seconds', sa.Integer(), nullable=False),
        sa.Column('max_delay_seconds', sa.Integer(), nullable=False),
        sa.Column('signature', sa.Text(), nullable=True),
        sa.Column('footer', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('paused_reason', sa.String(length=20), nullable=True),
        sa.Column('last_error', sa.String(length=500), nullable=True),
        sa.Column('last_tested_at', DT(), nullable=True),
        sa.Column('last_sent_at', DT(), nullable=True),
        sa.Column('next_send_at', DT(), nullable=True),
        sa.Column('imap_uidvalidity', sa.BigInteger(), nullable=True),
        sa.Column('imap_last_uid', sa.BigInteger(), nullable=True),
        sa.Column('last_checked_at', DT(), nullable=True),
        sa.Column('created_by_id', ID, nullable=True),
        *_stamps(),
        _fk(t, 'created_by_id', 'users', 'SET NULL'),
        sa.UniqueConstraint('application_id', 'email', name='uq_outreach_mailboxes_app_email'),
        *_tenant(t),
    )
    op.create_index('ix_outreach_mailboxes_status', t, ['status', 'last_checked_at'])

    t = 'outreach_sequences'
    op.create_table(
        t,
        sa.Column('id', ID, nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('steps', JT(), nullable=False),
        sa.Column('mailbox_ids', JT(), nullable=False),
        sa.Column('timezone', sa.String(length=64), nullable=False),
        sa.Column('send_days', JT(), nullable=False),
        sa.Column('window_start', sa.String(length=5), nullable=False),
        sa.Column('window_end', sa.String(length=5), nullable=False),
        sa.Column('include_guessed', sa.Boolean(), nullable=False),
        sa.Column('review_first', sa.Boolean(), nullable=False),
        sa.Column('ai_classify', sa.Boolean(), nullable=False),
        sa.Column('footer', sa.Text(), nullable=True),
        sa.Column('launched_at', DT(), nullable=True),
        sa.Column('launched_by_id', ID, nullable=True),
        sa.Column('created_by_id', ID, nullable=True),
        *_stamps(),
        _fk(t, 'launched_by_id', 'users', 'SET NULL'),
        _fk(t, 'created_by_id', 'users', 'SET NULL'),
        *_tenant(t),
    )
    op.create_index('ix_outreach_sequences_app', t, ['application_id', 'created_at'])
    op.create_index('ix_outreach_sequences_status', t, ['status'])

    t = 'outreach_acknowledgements'
    op.create_table(
        t,
        sa.Column('id', ID, nullable=False),
        sa.Column('user_id', ID, nullable=True),
        sa.Column('statement', sa.Text(), nullable=False),
        sa.Column('version', sa.String(length=10), nullable=False),
        sa.Column('ip_address', sa.String(length=64), nullable=True),
        sa.Column('accepted_at', DT(), nullable=False),
        _fk(t, 'user_id', 'users', 'SET NULL'),
        sa.UniqueConstraint('application_id', name='uq_outreach_acknowledgements_app'),
        *_tenant(t),
    )

    t = 'outreach_enrollments'
    op.create_table(
        t,
        sa.Column('id', ID, nullable=False),
        sa.Column('sequence_id', ID, nullable=False),
        sa.Column('person_id', ID, nullable=False),
        sa.Column('company_id', ID, nullable=False),
        sa.Column('email', sa.String(length=254), nullable=False),
        sa.Column('email_key', sa.String(length=254), nullable=False),
        sa.Column('live_key', sa.String(length=254), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('current_step', sa.Integer(), nullable=False),
        sa.Column('next_send_at', DT(), nullable=True),
        sa.Column('last_sent_at', DT(), nullable=True),
        sa.Column('mailbox_id', ID, nullable=True),
        sa.Column('personal_line', sa.Text(), nullable=True),
        sa.Column('personal_line_status', sa.String(length=10), nullable=False),
        sa.Column('overrides', JT(), nullable=True),
        sa.Column('approved_at', DT(), nullable=True),
        sa.Column('approved_by_id', ID, nullable=True),
        sa.Column('attention', sa.String(length=300), nullable=True),
        sa.Column('stop_reason', sa.String(length=200), nullable=True),
        sa.Column('replied_at', DT(), nullable=True),
        sa.Column('reply_class', sa.String(length=20), nullable=True),
        sa.Column('contact_id', ID, nullable=True),
        sa.Column('added_by_id', ID, nullable=True),
        *_stamps(),
        _fk(t, 'sequence_id', 'outreach_sequences', 'CASCADE'),
        _fk(t, 'person_id', 'prospect_people', 'CASCADE'),
        _fk(t, 'company_id', 'prospect_companies', 'CASCADE'),
        _fk(t, 'mailbox_id', 'outreach_mailboxes', 'SET NULL'),
        _fk(t, 'approved_by_id', 'users', 'SET NULL'),
        _fk(t, 'contact_id', 'contacts', 'SET NULL'),
        _fk(t, 'added_by_id', 'users', 'SET NULL'),
        sa.UniqueConstraint('sequence_id', 'email_key', name='uq_outreach_enrollments_seq_email'),
        sa.UniqueConstraint('application_id', 'live_key', name='uq_outreach_enrollments_live'),
        *_tenant(t),
    )
    op.create_index('ix_outreach_enrollments_due', t, ['status', 'next_send_at'])
    op.create_index('ix_outreach_enrollments_app_email', t, ['application_id', 'email_key'])
    op.create_index('ix_outreach_enrollments_seq', t, ['sequence_id', 'status'])

    t = 'outreach_messages'
    op.create_table(
        t,
        sa.Column('id', ID, nullable=False),
        sa.Column('enrollment_id', ID, nullable=False),
        sa.Column('sequence_id', ID, nullable=False),
        sa.Column('step', sa.Integer(), nullable=False),
        sa.Column('mailbox_id', ID, nullable=True),
        sa.Column('to_email', sa.String(length=254), nullable=False),
        sa.Column('subject', sa.String(length=500), nullable=True),
        sa.Column('body_text', sa.Text(), nullable=True),
        sa.Column('message_id_header', sa.String(length=255), nullable=True),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('error', sa.String(length=500), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('sent_at', DT(), nullable=True),
        sa.Column('bounced_at', DT(), nullable=True),
        _fk(t, 'enrollment_id', 'outreach_enrollments', 'CASCADE'),
        _fk(t, 'sequence_id', 'outreach_sequences', 'CASCADE'),
        _fk(t, 'mailbox_id', 'outreach_mailboxes', 'SET NULL'),
        sa.UniqueConstraint('enrollment_id', 'step', name='uq_outreach_messages_enrollment_step'),
        *_tenant(t),
    )
    op.create_index('ix_outreach_messages_mailbox', t, ['mailbox_id', 'sent_at'])
    op.create_index('ix_outreach_messages_msgid', t, ['message_id_header'])
    op.create_index('ix_outreach_messages_seq', t, ['sequence_id', 'status'])

    t = 'outreach_replies'
    op.create_table(
        t,
        sa.Column('id', ID, nullable=False),
        sa.Column('mailbox_id', ID, nullable=False),
        sa.Column('uid_key', sa.String(length=60), nullable=False),
        sa.Column('enrollment_id', ID, nullable=True),
        sa.Column('message_id', ID, nullable=True),
        sa.Column('kind', sa.String(length=12), nullable=False),
        sa.Column('classification', sa.String(length=20), nullable=True),
        sa.Column('from_email', sa.String(length=320), nullable=True),
        sa.Column('subject', sa.String(length=500), nullable=True),
        sa.Column('body', sa.Text(), nullable=True),
        sa.Column('message_id_header', sa.String(length=500), nullable=True),
        sa.Column('thread_id', ID, nullable=True),
        sa.Column('received_at', DT(), nullable=False),
        _fk(t, 'mailbox_id', 'outreach_mailboxes', 'CASCADE'),
        _fk(t, 'enrollment_id', 'outreach_enrollments', 'SET NULL'),
        _fk(t, 'message_id', 'outreach_messages', 'SET NULL'),
        _fk(t, 'thread_id', 'email_threads', 'SET NULL'),
        sa.UniqueConstraint('mailbox_id', 'uid_key', name='uq_outreach_replies_mailbox_uid'),
        *_tenant(t),
    )
    op.create_index('ix_outreach_replies_enrollment', t, ['enrollment_id'])
    op.create_index('ix_outreach_replies_app', t, ['application_id', 'received_at'])

    op.add_column('email_threads', sa.Column('outreach_mailbox_id', ID, nullable=True))
    op.create_foreign_key(op.f('fk_email_threads_outreach_mailbox_id_outreach_mailboxes'), 'email_threads',
                          'outreach_mailboxes', ['outreach_mailbox_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint(op.f('fk_email_threads_outreach_mailbox_id_outreach_mailboxes'), 'email_threads',
                       type_='foreignkey')
    op.drop_column('email_threads', 'outreach_mailbox_id')
    for t in ('outreach_replies', 'outreach_messages', 'outreach_enrollments', 'outreach_acknowledgements',
              'outreach_sequences', 'outreach_mailboxes'):
        op.drop_table(t)
