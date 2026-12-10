"""meeting_recordings: recording with everyone's consent (each browser's own microphone, in pieces) and AI notes.

Revision ID: 0059
Revises: 0058
Create Date: 2026-12-11 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models.base

revision: str = '0059'
down_revision: str | None = '0058'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DT = app.models.base.UTCDateTime


def upgrade() -> None:
    for name, col in (('recording', sa.Column('recording', sa.String(length=10), nullable=False,
                                              server_default='off')),
                      ('recording_started_at', sa.Column('recording_started_at', DT(), nullable=True)),
                      ('recording_deleted_at', sa.Column('recording_deleted_at', DT(), nullable=True)),
                      ('notes_status', sa.Column('notes_status', sa.String(length=12), nullable=False,
                                                 server_default='none')),
                      ('transcript', sa.Column('transcript', sa.JSON(), nullable=True)),
                      ('summary', sa.Column('summary', sa.Text(), nullable=True)),
                      ('notes', sa.Column('notes', sa.JSON(), nullable=True)),
                      ('notes_charge', sa.Column('notes_charge', sa.JSON(), nullable=True)),
                      ('notes_error', sa.Column('notes_error', sa.String(length=255), nullable=True))):
        op.add_column('meetings', col)
    op.add_column('meeting_participants', sa.Column('consent', sa.String(length=10), nullable=True))
    op.add_column('meeting_participants', sa.Column('consent_at', DT(), nullable=True))
    op.create_table(
        'meeting_recordings',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('organization_id', sa.String(length=36), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('meeting_id', sa.String(length=36), nullable=False),
        sa.Column('participant_id', sa.String(length=36), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False),
        sa.Column('offset_ms', sa.Integer(), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=False),
        sa.Column('storage_key', sa.String(length=300), nullable=True),
        sa.Column('bytes', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=True),
        sa.Column('created_at', DT(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['meeting_id'], ['meetings.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['participant_id'], ['meeting_participants.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('participant_id', 'seq', name='uq_meeting_recordings_piece'),
    )
    op.create_index('ix_meeting_recordings_meeting', 'meeting_recordings', ['meeting_id', 'offset_ms'])


def downgrade() -> None:
    op.drop_table('meeting_recordings')
    op.drop_column('meeting_participants', 'consent_at')
    op.drop_column('meeting_participants', 'consent')
    for name in ('notes_error', 'notes_charge', 'notes', 'summary', 'transcript', 'notes_status',
                 'recording_deleted_at', 'recording_started_at', 'recording'):
        op.drop_column('meetings', name)
