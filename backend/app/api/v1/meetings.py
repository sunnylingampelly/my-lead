"""Lead Orbit Meet: the team side (/apps/{app_id}/meetings) and the public side guests use without an account
(/public/meet/...: room info, join, and the signalling WebSocket)."""
import json

from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from app.api.deps import DB, AppCtx
from app.core.rate_limit import rate_limit
from app.services.meetings import rooms

router = APIRouter(prefix="/apps/{app_id}/meetings", tags=["Meetings"])
public = APIRouter(prefix="/public/meet", tags=["Meetings (public)"])


class MeetingIn(BaseModel):
    title: str = Field("", max_length=200)
    contact_id: str | None = Field(None, max_length=36)
    minutes: int = Field(30, ge=5, le=240)


class JoinIn(BaseModel):
    name: str = Field("", max_length=160)
    resume: str | None = Field(None, max_length=200)  # the token from an earlier join, to rejoin as the same person


@router.get("")
def list_meetings(ctx: AppCtx, db: DB, when: str = Query("upcoming", pattern="^(upcoming|past)$")):
    return rooms.list_meetings(db, ctx, when=when)


@router.get("/relay-stats")
def relay_stats(ctx: AppCtx, db: DB, days: int = Query(30, ge=1, le=365)):
    """How calls connected (direct vs through the relay), to see what the relay costs."""
    return rooms.relay_stats(db, ctx, days)


class MeetSettingsIn(BaseModel):
    recording: bool | None = None
    registration: str | None = Field(None, max_length=160)


@router.get("/settings")
def get_settings(ctx: AppCtx, db: DB):
    """Recording and AI notes on or off, the line shown to guests, and the clinic rules that apply."""
    from app.services.meetings import policy

    return policy.get_settings(db, ctx)


@router.patch("/settings")
def update_settings(body: MeetSettingsIn, ctx: AppCtx, db: DB):
    from app.services.meetings import policy

    out = policy.update_settings(db, ctx, recording=body.recording, registration=body.registration)
    db.commit()
    return out


@router.post("", status_code=201)
def create_meeting(body: MeetingIn, ctx: AppCtx, db: DB):
    m = rooms.create_now(db, ctx, title=body.title, contact_id=body.contact_id, minutes=body.minutes)
    db.commit()
    return rooms.meeting_out(db, m)


@router.get("/{meeting_id}")
def get_meeting(meeting_id: str, ctx: AppCtx, db: DB):
    return _detail(db, ctx, rooms.get(db, ctx, meeting_id))


def _detail(db, ctx, m) -> dict:
    """One meeting for its page: also the deal it's about (when the user can see the CRM)."""
    from app.services.meetings import notes

    return {**rooms.meeting_out(db, m), "deal": notes.deal_brief(db, ctx, m)}


@router.post("/{meeting_id}/join")
def join_as_host(meeting_id: str, body: JoinIn, request: Request, ctx: AppCtx, db: DB):
    out = rooms.join_host(db, ctx, meeting_id, request.headers.get("user-agent"), body.resume)
    db.commit()
    return out


@router.post("/{meeting_id}/notes")
def make_notes(meeting_id: str, ctx: AppCtx, db: DB):
    """Make (or retry) the AI notes of a recorded meeting. Charged from the wallet when they're ready."""
    from app.services.meetings import notes

    m = notes.request(db, ctx, meeting_id)
    db.commit()
    db.refresh(m)
    return _detail(db, ctx, m)


@router.post("/{meeting_id}/action-items/{index}/task")
def action_item_task(meeting_id: str, index: int, ctx: AppCtx, db: DB):
    """Turn one suggested action item into a CRM task."""
    from app.services.meetings import notes

    item = notes.make_task(db, ctx, meeting_id, index)
    db.commit()
    return item


@router.post("/{meeting_id}/crm-updates/{index}/apply")
def apply_crm_update(meeting_id: str, index: int, ctx: AppCtx, db: DB):
    """Apply one CRM update the notes suggested (a stage move, the amount or the close date) to the deal."""
    from app.services.meetings import notes

    notes.apply_crm_update(db, ctx, meeting_id, index)
    db.commit()
    return _detail(db, ctx, rooms.get(db, ctx, meeting_id))


@router.post("/{meeting_id}/deal")
def create_deal(meeting_id: str, ctx: AppCtx, db: DB):
    """Create a deal for the meeting's contact, with the notes' suggested stage, amount and close date."""
    from app.services.meetings import notes

    notes.create_deal(db, ctx, meeting_id)
    db.commit()
    return _detail(db, ctx, rooms.get(db, ctx, meeting_id))


@router.post("/{meeting_id}/end")
async def end_meeting(meeting_id: str, ctx: AppCtx, db: DB):
    from app.services.meetings import session

    m = rooms.end(db, ctx, meeting_id)
    db.commit()
    await session.end_room(m.id)
    return rooms.meeting_out(db, m)


@public.get("/{token}", dependencies=[Depends(rate_limit("meet_info", 60))])
def room_info(token: str, db: DB):
    return rooms.public_info(db, token)


@public.post("/{token}/join", dependencies=[Depends(rate_limit("meet_join", 20))])
def join_as_guest(token: str, body: JoinIn, request: Request, db: DB):
    out = rooms.join_guest(db, token, body.name, request.headers.get("user-agent"), body.resume)
    db.commit()
    return out


@public.post("/recording", dependencies=[Depends(rate_limit("meet_piece", 120))])
async def upload_piece(request: Request, db: DB, token: str = Query(..., max_length=200), seq: int = Query(..., ge=0,
                       le=100_000), offset_ms: int = Query(0, ge=0), duration_ms: int = Query(0, ge=0)):
    """One recorded piece of this participant's own microphone (they agreed to recording)."""
    from app.core.errors import NotFound

    pid = rooms.participant_for(token)
    if not pid:
        raise NotFound("Meeting not found")
    data = await request.body()
    return rooms.save_piece(db, pid, seq=seq, offset_ms=offset_ms, duration_ms=duration_ms, data=data)


@public.websocket("/ws")
async def signalling(websocket: WebSocket, token: str = ""):
    """The signalling socket of one participant (the token comes from a join)."""
    from app.services.meetings import session

    pid = rooms.participant_for(token)
    if not pid:
        await websocket.close(code=1008)
        return
    await websocket.accept()

    async def receive() -> dict | None:
        try:
            raw = await websocket.receive_text()
        except WebSocketDisconnect:
            return None
        if len(raw) > 64_000:
            return {}
        try:
            msg = json.loads(raw)
        except ValueError:
            return {}
        return msg if isinstance(msg, dict) else {}

    async def send(msg: dict) -> None:
        try:
            await websocket.send_text(json.dumps(msg, default=str))
        except (WebSocketDisconnect, RuntimeError):
            pass

    await session.run(pid, receive, send)
    try:
        await websocket.close()
    except RuntimeError:
        pass
