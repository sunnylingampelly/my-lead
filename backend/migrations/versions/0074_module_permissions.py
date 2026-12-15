"""module_permissions: each module gets its own permissions (WhatsApp, Messenger & Instagram, AI calls, bookings,
lead sources, quotes, Prospect finder, cold outreach). Built-in roles get them through app.core.permissions; custom
roles saved before the split get the module permissions their shared ones used to cover, so nobody loses access.

Revision ID: 0074
Revises: 0073
Create Date: 2026-12-14 20:00:00
"""
import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0074'
down_revision: str | None = '0073'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copy of app.core.permissions.MODULE_SPLIT as shipped in this revision.
SPLIT = {
    "chat.read": ("whatsapp.read", "social.read"),
    "chat.reply": ("whatsapp.reply", "social.reply"),
    "campaigns.read": ("whatsapp.read", "voice.read"),
    "campaigns.write": ("whatsapp.write", "voice.write"),
    "campaigns.launch": ("whatsapp.launch", "voice.launch", "outreach.launch"),
    "forms.read": ("bookings.read", "lead_sources.read"),
    "forms.write": ("bookings.write", "lead_sources.write"),
    "crm.read": ("quotes.read", "prospects.read", "outreach.read"),
    "crm.write": ("quotes.write", "prospects.write", "outreach.write"),
}
NEW = sorted({p for ps in SPLIT.values() for p in ps})

_cr = sa.table("custom_roles", sa.column("id"), sa.column("permissions", sa.JSON()))


def _load(v) -> list[str]:
    if isinstance(v, str):
        v = json.loads(v or "[]")
    return list(v or [])


def upgrade() -> None:
    if op.get_context().as_sql:  # offline SQL: run `python -m app.cli sync-rbac` and re-save custom roles afterwards
        return
    from app.core.rbac_sync import sync_rbac

    conn = op.get_bind()
    sync_rbac(conn)
    for rid, perms in conn.execute(sa.select(_cr.c.id, _cr.c.permissions)).all():
        old = _load(perms)
        new = sorted(set(old) | {m for p in old for m in SPLIT.get(p, ())})
        if new != sorted(old):
            conn.execute(sa.update(_cr).where(_cr.c.id == rid).values(permissions=new))


def downgrade() -> None:
    conn = op.get_bind()
    for rid, perms in conn.execute(sa.select(_cr.c.id, _cr.c.permissions)).all():
        old = _load(perms)
        kept = [p for p in old if p not in NEW]
        if kept != old:
            conn.execute(sa.update(_cr).where(_cr.c.id == rid).values(permissions=kept))
    conn.execute(sa.text("DELETE FROM role_permissions WHERE permission_key IN :keys")
                 .bindparams(sa.bindparam("keys", expanding=True)), {"keys": NEW})
    conn.execute(sa.text("DELETE FROM permissions WHERE `key` IN :keys")
                 .bindparams(sa.bindparam("keys", expanding=True)), {"keys": NEW})
