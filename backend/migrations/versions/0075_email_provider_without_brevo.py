"""email_provider_without_brevo: Brevo is no longer an email provider. Applications that had it chosen send through
Amazon SES (the platform's live email provider) instead of silently falling back to simulation.

Revision ID: 0075
Revises: 0074
Create Date: 2026-12-16 18:00:00
"""
from collections.abc import Sequence

from alembic import op

revision: str = '0075'
down_revision: str | None = '0074'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE application_settings SET default_email_provider = 'ses' "
               "WHERE default_email_provider = 'brevo'")


def downgrade() -> None:
    # Which applications had Brevo isn't recorded, and the Brevo adapter is gone: nothing to restore.
    pass
