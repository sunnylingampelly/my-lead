"""site_assistant_welcome: turn on the welcome popup, the "Ask AI" launcher and the Lead Orbit logo as avatar for the
leadorbit.si assistant that was created before they were its defaults. Only settings nobody has changed are touched.

Revision ID: 0066
Revises: 0065
Create Date: 2026-12-12 23:30:00
"""
import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0066'
down_revision: str | None = '0065'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_MESSAGE = "Hi there! Have a question? I'm here to help."
PROACTIVE = {"enabled": True, "delay_seconds": 6, "paths": [],
             "message": "Hi there! \U0001F44B Want a quick tour of Lead Orbit, or help picking the right plan?"}
LAUNCHER = {"launcher_icon": "sparkles", "launcher_text": "Ask AI", "subtitle": "AI assistant · replies instantly"}


def _load(v):
    if isinstance(v, dict):
        return v
    try:
        return json.loads(v or "{}")
    except (TypeError, ValueError):
        return {}


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT b.id, b.proactive, b.appearance, b.avatar_url FROM chat_bots b "
        "JOIN organizations o ON o.id = b.organization_id "
        "WHERE o.is_platform = 1")).all()
    from app.services.platform_assistant import avatar_url

    for bot_id, proactive, appearance, avatar in rows:
        p, a = _load(proactive), _load(appearance)
        if not p.get("enabled") and p.get("message", DEFAULT_MESSAGE) == DEFAULT_MESSAGE:
            p = {**p, **PROACTIVE}
        if a.get("launcher_icon", "chat") == "chat" and not a.get("launcher_text"):
            a = {**a, **LAUNCHER}
        conn.execute(sa.text("UPDATE chat_bots SET proactive = :p, appearance = :a, avatar_url = :av WHERE id = :id"),
                     {"p": json.dumps(p), "a": json.dumps(a), "av": avatar or avatar_url(), "id": bot_id})


def downgrade() -> None:
    pass  # settings only; nothing to undo
