"""Write with AI for email content (campaign editor, one-off email, form auto-reply): /apps/{app_id}/ai-writing."""
from fastapi import APIRouter

from app.api.deps import DB, AppCtx
from app.services import ai_writing

router = APIRouter(prefix="/apps/{app_id}/ai-writing", tags=["AI writing"])


@router.post("")
def write(body: ai_writing.WriteRequest, ctx: AppCtx, db: DB):
    """Subject ideas, a rewrite or a full draft. Metered from the wallet; simulated (free) without an AI key."""
    return ai_writing.write(db, ctx, body)
