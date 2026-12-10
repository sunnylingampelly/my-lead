"""One participant's signalling WebSocket in a Lead Orbit Meet room.

Client -> server: {"type": "signal", "to": <peer id>, "data": {...}} (WebRTC offer / answer / ICE candidate),
{"type": "chat", "text"}, {"type": "state", "audio", "video", "screen"}, {"type": "stats", "connection": {...}},
{"type": "ping"}, {"type": "record", "on"} (host), {"type": "consent", "granted"}.
Server -> client: {"type": "welcome", "you", "peers": [{"id", "role", "name"}], "recording"},
{"type": "recording", "state": "off|pending|on|declined", "by"} (pending: everyone who hasn't agreed is asked, and
nobody records until all have), {"type": "peer-joined", "peer"},
{"type": "peer-left", "id"}, {"type": "signal", "from", "data"}, {"type": "chat", "from", "name", "text", "at"},
{"type": "state", "from", ...}, {"type": "ended"}, {"type": "full"}, {"type": "pong"}.

Rooms hold two people (1:1 peer-to-peer calls). The participant already in the room makes the WebRTC offer when
someone joins; the newcomer answers. Database work runs in a thread so the event loop never blocks."""
import asyncio
import time
from collections.abc import Awaitable, Callable

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.meetings import MeetingParticipant
from app.services.meetings import rooms
from app.services.meetings.hub import hub
from app.utils.time import utcnow

log = get_logger(__name__)
MAX_PEOPLE = 2
MAX_CHAT = 2000

Receive = Callable[[], Awaitable[dict | None]]
Send = Callable[[dict], Awaitable[None]]


def _load(pid: str) -> dict | None:
    with SessionLocal() as db:
        p = db.get(MeetingParticipant, pid)
        return {"meeting_id": p.meeting_id, "role": p.role, "name": p.name} if p else None


def _entered(pid: str, others: list[dict]) -> bool:
    with SessionLocal() as db:
        return rooms.entered(db, pid, others) is not None


def _left(pid: str, seconds: int, together: int, empty: bool) -> None:
    with SessionLocal() as db:
        rooms.left(db, pid, seconds, together, empty)


def _stats(pid: str, report: dict) -> None:
    with SessionLocal() as db:
        rooms.connection_report(db, pid, report)


def _record(pid: str, on: bool, present: list[str]) -> str | None:
    with SessionLocal() as db:
        return rooms.set_recording(db, pid, on, present)


def _consent(pid: str, granted: bool, present: list[str]) -> str | None:
    with SessionLocal() as db:
        return rooms.give_consent(db, pid, granted, present)


def _room_recording(meeting_id: str, present: list[str]) -> str:
    with SessionLocal() as db:
        return rooms.recording_for_room(db, meeting_id, present)


async def run(pid: str, receive: Receive, send: Send) -> None:
    me = await asyncio.to_thread(_load, pid)
    if me is None:
        await send({"type": "ended", "reason": "invalid"})
        return
    room, h = me["meeting_id"], hub()
    present = {k: v for k, v in (await h.present(room)).items() if k != pid}
    if len(present) >= MAX_PEOPLE:
        await send({"type": "full"})
        return
    if not await asyncio.to_thread(_entered, pid, list(present.values())):
        await send({"type": "ended", "reason": "closed"})
        return
    since = time.time()
    info = {"id": pid, "role": me["role"], "name": me["name"], "since": since}
    sub = await h.subscribe(room)
    await h.enter(room, pid, info)
    recording = await asyncio.to_thread(_room_recording, room, [*present, pid])
    await send({"type": "welcome", "you": pid, "recording": recording,
                "peers": [{k: v.get(k) for k in ("id", "role", "name")} for v in present.values()]})
    await h.publish(room, {"type": "peer-joined", "from": pid,
                           "peer": {"id": pid, "role": me["role"], "name": me["name"]}})
    if recording != "off":
        await h.publish(room, {"type": "recording", "from": "server", "state": recording})

    async def from_hub():
        while True:
            msg = await sub.get()
            # Your own chat lines come back too, so they show in your panel (in order, with the server time).
            if (msg.get("from") == pid and msg.get("type") != "chat") or (msg.get("to") and msg["to"] != pid):
                continue
            await send({k: v for k, v in msg.items() if k != "to"})
            if msg.get("type") == "ended":
                return

    async def from_client():
        while True:
            msg = await receive()
            if msg is None:
                return
            kind = msg.get("type")
            if kind == "ping":
                await h.touch(room, pid)
                await send({"type": "pong"})
            elif kind == "signal" and isinstance(msg.get("data"), dict) and msg.get("to"):
                await h.publish(room, {"type": "signal", "from": pid, "to": str(msg["to"])[:36], "data": msg["data"]})
            elif kind == "chat" and str(msg.get("text") or "").strip():
                await h.publish(room, {"type": "chat", "from": pid, "name": me["name"],
                                       "text": str(msg["text"]).strip()[:MAX_CHAT], "at": utcnow().isoformat()})
            elif kind == "state":
                await h.publish(room, {"type": "state", "from": pid,
                                       **{k: bool(msg.get(k)) for k in ("audio", "video", "screen")}})
            elif kind == "stats" and isinstance(msg.get("connection"), dict):
                await asyncio.to_thread(_stats, pid, msg["connection"])
            elif kind in ("record", "consent"):
                here = list((await h.present(room)).keys())
                if kind == "record":
                    state = await asyncio.to_thread(_record, pid, bool(msg.get("on")), here)
                else:
                    state = await asyncio.to_thread(_consent, pid, bool(msg.get("granted")), here)
                if state is not None:
                    await h.publish(room, {"type": "recording", "from": "server", "state": state,
                                           "by": me["name"]})

    tasks = [asyncio.create_task(from_hub()), asyncio.create_task(from_client())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()

        async def cleanup():
            await sub.close()
            others = {k: v for k, v in (await h.present(room)).items() if k != pid}
            await h.leave(room, pid)
            await h.publish(room, {"type": "peer-left", "from": pid, "id": pid})
            now = time.time()
            together = sum(int(now - max(since, float(o.get("since") or now))) for o in others.values())
            await asyncio.to_thread(_left, pid, int(now - since), min(together, int(now - since)), not others)
            if others:  # someone who declined (or hadn't answered) left: recording may resume
                state = await asyncio.to_thread(_room_recording, room, list(others))
                if state != "off":
                    await h.publish(room, {"type": "recording", "from": "server", "state": state})

        # The server may cancel this connection's task when the socket closes (or on a restart): the leave is
        # still recorded, so presence, attendance and the room's status stay right.
        done = asyncio.ensure_future(cleanup())
        _CLEANUPS.add(done)
        done.add_done_callback(_finished)
        try:
            await asyncio.shield(done)
        except asyncio.CancelledError:
            pass


_CLEANUPS: set[asyncio.Future] = set()


def _finished(f: asyncio.Future) -> None:
    _CLEANUPS.discard(f)
    if not f.cancelled() and f.exception() is not None:
        log.error("meet_leave_record_failed", error=str(f.exception())[:200])


async def end_room(meeting_id: str) -> None:
    """The host ended the meeting: everyone's call is closed."""
    await hub().publish(meeting_id, {"type": "ended", "from": "server", "reason": "host_ended"})
