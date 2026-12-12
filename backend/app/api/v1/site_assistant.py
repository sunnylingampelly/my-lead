"""Lead Orbit's own website assistant: the console (super admins, /admin/site-assistant) and the marketing site's
install details (/public/site-assistant). See services/platform_assistant."""
from fastapi import APIRouter, Response

from app.api.deps import DB
from app.api.v1.admin import Super
from app.services import platform_assistant as pa

router = APIRouter(prefix="/admin/site-assistant", tags=["Platform admin"])
public = APIRouter(prefix="/public", tags=["Public"])


@router.get("")
def overview(me: Super, db: DB):
    """Sets up the internal workspace and assistant on first use, refreshes the built-in knowledge, and returns
    where to train it (its application and bot) with the last 30 days' figures."""
    _, app, bot = pa.ensure(db, me)
    pa.sync_knowledge(db, bot)
    db.commit()
    return pa.overview(db, app, bot)


@router.post("/sync")
def sync(me: Super, db: DB):
    _, app, bot = pa.ensure(db, me)
    result = pa.sync_knowledge(db, bot)
    db.commit()
    return {**pa.overview(db, app, bot), "sync": result}


@public.get("/site-assistant")
def site_assistant(response: Response, db: DB):
    response.headers["Cache-Control"] = "public, max-age=300"
    return pa.public_config(db)
