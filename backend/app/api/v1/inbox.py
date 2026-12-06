"""The unified inbox: website chats and email replies in one list, and the email conversations (read, reply by
email, assign, close / reopen). Chat conversations keep their own endpoints in chat.py."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from app.api.deps import DB, AppCtx
from app.schemas.chat import AssignBody
from app.schemas.common import PageParams
from app.services.inbox import threads

router = APIRouter(prefix="/apps/{app_id}/chat/inbox", tags=["Inbox"])


class EmailReplyIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=20_000)
    sender_id: str | None = Field(None, max_length=36)


@router.get("/items")
def inbox_items(ctx: AppCtx, db: DB, params: Annotated[PageParams, Depends()],
                channel: str = Query("all", max_length=10), filter: str = Query("open", max_length=20),
                q: str | None = Query(None, max_length=100)):
    return threads.list_items(db, ctx, params, channel, filter, q)


@router.get("/email/{thread_id}")
def email_detail(thread_id: str, ctx: AppCtx, db: DB):
    return threads.detail(db, ctx, thread_id)


@router.post("/email/{thread_id}/messages", status_code=status.HTTP_201_CREATED)
def email_reply(thread_id: str, body: EmailReplyIn, ctx: AppCtx, db: DB):
    m = threads.reply(db, ctx, thread_id, body.body, body.sender_id)
    db.commit()
    return m


@router.post("/email/{thread_id}/assign")
def email_assign(thread_id: str, body: AssignBody, ctx: AppCtx, db: DB):
    threads.assign(db, ctx, thread_id, body.user_id)
    db.commit()
    return threads.detail(db, ctx, thread_id)


@router.post("/email/{thread_id}/close")
def email_close(thread_id: str, ctx: AppCtx, db: DB):
    threads.set_status(db, ctx, thread_id, "closed")
    db.commit()
    return threads.detail(db, ctx, thread_id)


@router.post("/email/{thread_id}/reopen")
def email_reopen(thread_id: str, ctx: AppCtx, db: DB):
    threads.set_status(db, ctx, thread_id, "open")
    db.commit()
    return threads.detail(db, ctx, thread_id)


@router.post("/email/{thread_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def email_read(thread_id: str, ctx: AppCtx, db: DB):
    threads.mark_read(db, ctx, thread_id)
    db.commit()
