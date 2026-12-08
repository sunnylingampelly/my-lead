"""outreach_oauth: "Sign in with Microsoft" (Microsoft Graph: send and read replies) and "Sign in with Google"
(Gmail API, send only) mailboxes for Outreach: the mailbox's auth type, encrypted OAuth tokens, granted scopes and
the connected account; server settings and the password become optional (only app-password mailboxes have them);
the Graph inbox watermark; forwarding replies to the owner's Gmail; the Gmail thread of a sent step; and the
single-use OAuth states of the connect flow.

Revision ID: 0048
Revises: 0047
Create Date: 2026-12-07 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0048'
down_revision: str | None = '0047'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime
JT = app.models.base.JSONText
ID = sa.String(length=36)
T = 'outreach_mailboxes'
SERVER = [('smtp_host', sa.String(253)), ('smtp_port', sa.Integer()), ('smtp_security', sa.String(8)),
          ('imap_host', sa.String(253)), ('imap_port', sa.Integer()), ('imap_security', sa.String(8)),
          ('username', sa.String(254)), ('password_enc', sa.Text())]


def upgrade() -> None:
    op.add_column(T, sa.Column('auth_type', sa.String(10), nullable=False, server_default='password'))
    for name, type_ in SERVER:
        op.alter_column(T, name, existing_type=type_, nullable=True)
    op.add_column(T, sa.Column('oauth_refresh_enc', sa.Text(), nullable=True))
    op.add_column(T, sa.Column('oauth_access_enc', sa.Text(), nullable=True))
    op.add_column(T, sa.Column('oauth_expires_at', DT(), nullable=True))
    op.add_column(T, sa.Column('oauth_scopes', sa.String(1000), nullable=True))
    op.add_column(T, sa.Column('oauth_account', sa.String(254), nullable=True))
    op.add_column(T, sa.Column('oauth_subject', sa.String(255), nullable=True))
    op.add_column(T, sa.Column('oauth_tenant', sa.String(64), nullable=True))
    op.add_column(T, sa.Column('oauth_connected_at', DT(), nullable=True))
    op.add_column(T, sa.Column('poll_cursor', JT(), nullable=True))
    op.add_column(T, sa.Column('forward_replies', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column('outreach_messages', sa.Column('provider_thread_id', sa.String(255), nullable=True))

    op.create_table(
        'outreach_oauth_states',
        sa.Column('id', ID, nullable=False),
        sa.Column('user_id', ID, nullable=False),
        sa.Column('organization_id', ID, nullable=False),
        sa.Column('application_id', ID, nullable=False),
        sa.Column('provider', sa.String(10), nullable=False),
        sa.Column('mailbox_id', ID, nullable=True),
        sa.Column('session_family_id', ID, nullable=False),
        sa.Column('browser_hash', sa.String(64), nullable=False),
        sa.Column('code_verifier_encrypted', sa.Text(), nullable=False),
        sa.Column('created_at', DT(), nullable=False),
        sa.Column('expires_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_outreach_oauth_states_user_id_users'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name=op.f('fk_outreach_oauth_states_organization_id_organizations'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'],
                                name=op.f('fk_outreach_oauth_states_application_id_applications'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_outreach_oauth_states')),
    )
    op.create_index('ix_outreach_oauth_states_expires', 'outreach_oauth_states', ['expires_at'])


def downgrade() -> None:
    op.drop_index('ix_outreach_oauth_states_expires', table_name='outreach_oauth_states')
    op.drop_table('outreach_oauth_states')
    op.drop_column('outreach_messages', 'provider_thread_id')
    # Signed-in mailboxes have no server settings or password: they can't exist before this revision.
    op.execute(sa.text("DELETE FROM outreach_mailboxes WHERE auth_type <> 'password' OR password_enc IS NULL"))
    for col in ('forward_replies', 'poll_cursor', 'oauth_connected_at', 'oauth_tenant', 'oauth_subject',
                'oauth_account', 'oauth_scopes', 'oauth_expires_at', 'oauth_access_enc', 'oauth_refresh_enc'):
        op.drop_column(T, col)
    for name, type_ in SERVER:
        op.alter_column(T, name, existing_type=type_, nullable=False)
    op.drop_column(T, 'auth_type')
