"""Public voice endpoints: recordings fetched by Telnyx, the Telnyx call webhook, the AI-agent WebSocket, the
Exotel status callback and audio stream, and the simulator hook.

Recording URLs carry HMAC-signed tokens bound to one recording. Telnyx webhooks are verified with Telnyx's Ed25519
signature (required whenever TELNYX_PUBLIC_KEY is set, and always in production), stored once by event id and
processed in the background (services/voice/telnyx_flow.py answers each event with the next call command).
"""
import hmac
import json

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from sqlalchemy import select

from app.api.deps import DB
from app.api.v1.public_email import simulation_signature
from app.core.config import settings
from app.core.errors import NotFound, Unauthorized
from app.core.rate_limit import rate_limit
from app.models.email import WebhookEvent
from app.services.voice import library

router = APIRouter(tags=["Public voice"])
NO_STORE = {"Cache-Control": "no-store, private"}


@router.get("/public/voice/audio/{token}", include_in_schema=False)
def audio(token: str, db: DB):
    found = library.read_audio(db, token)
    if found is None:
        raise NotFound("Recording not found")
    data, content_type = found
    return Response(content=data, media_type=content_type, headers=NO_STORE)


def _store(db, provider: str, event_id: str, payload: dict) -> None:
    if not event_id or db.scalar(select(WebhookEvent.id).where(WebhookEvent.provider == provider,
                                                               WebhookEvent.event_id == event_id[:255])):
        return
    w = WebhookEvent(provider=provider, channel="voice", event_id=event_id[:255], event_type="status",
                     payload=payload, signature_valid=True)
    db.add(w)
    db.commit()
    from app.tasks.voice import process_voice_webhook
    from app.workers.dispatch import dispatch

    dispatch(process_voice_webhook, w.id)


@router.post("/webhooks/voice/telnyx", include_in_schema=False)
async def telnyx_webhook(request: Request, db: DB):
    """Every Telnyx Call Control event. Our call, attempt and script step travel in client_state."""
    from app.providers.voice.telnyx import decode_state, verify_signature

    body = await request.body()
    if settings.TELNYX_PUBLIC_KEY or settings.ENVIRONMENT == "production":
        if not settings.TELNYX_PUBLIC_KEY or not verify_signature(
                settings.TELNYX_PUBLIC_KEY, request.headers.get("telnyx-signature-ed25519", ""),
                request.headers.get("telnyx-timestamp", ""), body):
            raise Unauthorized("Invalid signature", code="INVALID_SIGNATURE")
    try:
        data = (json.loads(body or b"{}") or {}).get("data") or {}
    except ValueError:
        return Response(status_code=204)
    p = data.get("payload") or {}
    state = decode_state(p.get("client_state"))
    event_id = str(data.get("id") or "")
    if event_id and not state.get("c") and data.get("event_type") == "call.initiated" \
            and p.get("direction") == "incoming":
        # Someone is calling one of our numbers (an AI receptionist): handled in the background.
        _store(db, "voice_telnyx", event_id, {"event": "call.incoming", "inbound": True, "ccid": p.get("call_control_id"),
                                              "to": str(p.get("to") or "")[:20], "from": str(p.get("from") or "")[:20],
                                              "occurred_at": data.get("occurred_at")})
        return Response(status_code=204)
    if not event_id or not state.get("c"):
        return Response(status_code=204)  # not one of our calls (or a test ping)
    _store(db, "voice_telnyx", event_id, {
        "event": data.get("event_type"), "occurred_at": data.get("occurred_at"), "call_ref": state["c"],
        "attempt": state.get("a"), "step": state.get("s"), "ccid": p.get("call_control_id"),
        "hangup_cause": p.get("hangup_cause"), "start_time": p.get("start_time"), "end_time": p.get("end_time"),
        "result": p.get("result"), "digit": p.get("digit"), "digits": p.get("digits"), "status": p.get("status"),
        "reason": p.get("reason")})
    return Response(status_code=204)


@router.post("/webhooks/voice/exotel/{secret}", include_in_schema=False)
async def exotel_webhook(secret: str, request: Request, db: DB):
    """Exotel status callbacks (answered, terminal). Exotel doesn't sign them: the path carries the connection's
    random token, and the call must belong to that connection's workspace (checked when the event is processed)."""
    from app.providers.voice.exotel import parse_callback
    from app.services.voice import connections

    conn = connections.by_token(db, "exotel", secret)
    if conn is None:
        raise Unauthorized("Invalid callback", code="INVALID_SIGNATURE")
    raw: dict = {}
    if "json" in (request.headers.get("content-type") or ""):
        try:
            data = json.loads(await request.body() or b"{}")
            raw = data if isinstance(data, dict) else {}
        except ValueError:
            return Response(status_code=204)
    else:
        form = await request.form()
        raw = {k: v for k, v in form.items() if isinstance(v, str)}
    p = parse_callback(raw)
    if not p["sid"] or not p["call_ref"]:
        return Response(status_code=204)  # not one of our calls
    event_id = f"{p['sid']}:{p['event'] or 'status'}:{p['status']}"
    _store(db, "voice_exotel", event_id, {**p, "app_ref": conn.application_id})
    return Response(status_code=204)


@router.websocket("/public/voice/exotel/{call_id}/{token}/ws")
async def exotel_stream(websocket: WebSocket, call_id: str, token: str):
    """Exotel's bidirectional audio stream for one call (message or AI agent). The token is bound to the call."""
    from app.services.voice import relay
    from app.services.voice.exotel_stream import ExotelBridge

    if not relay.verify(call_id, token):
        await websocket.close(code=1008)
        return
    await websocket.accept()

    async def receive() -> dict | None:
        try:
            raw = await websocket.receive_text()
        except (WebSocketDisconnect, RuntimeError):
            return None
        try:
            msg = json.loads(raw)
        except ValueError:
            return {}
        return msg if isinstance(msg, dict) else {}

    async def send(msg: dict) -> None:
        try:
            await websocket.send_text(json.dumps(msg))
        except (WebSocketDisconnect, RuntimeError):
            pass

    async def close() -> None:
        try:
            await websocket.close()
        except RuntimeError:
            pass

    await ExotelBridge(call_id, receive, send, close=close).run()
    await close()


# ------------------------------------------------------------------ AI agents (Telnyx Conversation Relay)


@router.websocket("/public/voice/agent/{call_id}/ws")
async def agent_socket(websocket: WebSocket, call_id: str, token: str = ""):
    """Conversation Relay WebSocket for one AI-agent call. The token is an HMAC bound to the call id."""
    from app.services.voice import relay

    if not relay.verify(call_id, token):
        await websocket.close(code=1008)
        return
    await websocket.accept()

    async def receive() -> dict | None:
        try:
            raw = await websocket.receive_text()
        except WebSocketDisconnect:
            return None
        try:
            msg = json.loads(raw)
        except ValueError:
            return {}
        return msg if isinstance(msg, dict) else {}

    async def send(msg: dict) -> None:
        try:
            await websocket.send_text(json.dumps(msg))
        except (WebSocketDisconnect, RuntimeError):
            pass

    await relay.RelaySession(call_id, receive, send).run()
    try:
        await websocket.close()
    except RuntimeError:
        pass


# ------------------------------------------------------------------ the business's own provider accounts


def _socket_io(websocket: WebSocket):
    async def receive() -> dict | None:
        try:
            raw = await websocket.receive_text()
        except (WebSocketDisconnect, RuntimeError):
            return None
        try:
            msg = json.loads(raw)
        except ValueError:
            return {}
        return msg if isinstance(msg, dict) else {}

    async def send(msg: dict) -> None:
        try:
            await websocket.send_text(json.dumps(msg))
        except (WebSocketDisconnect, RuntimeError):
            pass

    async def close() -> None:
        try:
            await websocket.close()
        except RuntimeError:
            pass

    return receive, send, close


@router.websocket("/public/voice/stream/{provider}/{call_id}/{token}/ws")
async def provider_stream(websocket: WebSocket, provider: str, call_id: str, token: str):
    """A provider's bidirectional audio stream for one call (Exotel, Twilio or Plivo). The token is bound to the call."""
    from app.services.voice import relay, wire
    from app.services.voice.exotel_stream import ExotelBridge

    if provider not in wire.WIRES or not relay.verify(call_id, token):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    receive, send, close = _socket_io(websocket)
    await ExotelBridge(call_id, receive, send, close=close, wire=wire.for_provider(provider)).run()
    await close()


async def _params(request: Request) -> dict[str, str]:
    if "json" in (request.headers.get("content-type") or ""):
        try:
            data = json.loads(await request.body() or b"{}")
        except ValueError:
            return {}
        return {k: str(v) for k, v in data.items() if isinstance(v, str | int)} if isinstance(data, dict) else {}
    form = await request.form()
    return {k: v for k, v in form.items() if isinstance(v, str)}


def _connection(db, provider: str, token: str):
    from app.services.voice import connections

    conn = connections.by_token(db, provider, token) if provider in ("twilio", "plivo") else None
    if conn is None:
        raise Unauthorized("Unknown connection", code="INVALID_SIGNATURE")
    return conn


def _twilio_signed(conn, url: str, params: dict, request: Request) -> None:
    from app.providers.voice.twilio import valid_signature
    from app.services.voice import connections

    if not valid_signature(connections.creds(conn)["auth_token"], url, params,
                           request.headers.get("x-twilio-signature", "")):
        raise Unauthorized("Invalid signature", code="INVALID_SIGNATURE")


@router.post("/webhooks/voice/{provider}/{token}/status/{call_id}/{attempt}", include_in_schema=False,
             dependencies=[Depends(rate_limit("voice_status", 600))])
async def provider_status(provider: str, token: str, call_id: str, attempt: int, request: Request, db: DB):
    """Twilio / Plivo progress for one outbound call attempt (ringing, answered, ended with the talk time)."""
    from app.models.voice import VoiceCall
    from app.services.voice import connections

    conn = _connection(db, provider, token)
    params = await _params(request)
    if provider == "twilio":
        _twilio_signed(conn, connections.status_url(conn, call_id, attempt), params, request)
        from app.providers.voice.twilio import parse_callback
    else:
        from app.providers.voice.plivo import parse_callback
    call = db.get(VoiceCall, call_id)
    if call is None or call.application_id != conn.application_id:
        return Response(status_code=204)
    p = parse_callback(params)
    if not p["status"]:
        return Response(status_code=204)
    event_id = f"{p['sid'] or call_id}:{attempt}:{p['status']}"
    _store(db, f"voice_{provider}", event_id, {**p, "call_ref": call_id, "attempt": attempt,
                                               "app_ref": conn.application_id})
    return Response(status_code=204)


@router.post("/webhooks/voice/{provider}/{token}/status", include_in_schema=False)
async def provider_status_inbound(provider: str, token: str, request: Request, db: DB):
    """Status for inbound calls: their talk time is measured on the stream, so these are only checked."""
    from app.services.voice import connections

    conn = _connection(db, provider, token)
    if provider == "twilio":
        _twilio_signed(conn, connections.status_url(conn), await _params(request), request)
    return Response(status_code=204)


def _xml(body: str) -> Response:
    return Response(content=body, media_type="application/xml", headers=NO_STORE)


@router.post("/public/voice/plivo/{token}/answer/{call_id}/{attempt}", include_in_schema=False,
             dependencies=[Depends(rate_limit("voice_answer", 120))])
async def plivo_answer(token: str, call_id: str, attempt: int, request: Request, db: DB):
    """Plivo: the person answered an outbound call; stream it to our WebSocket."""
    from app.models.voice import VoiceCall
    from app.providers.voice.plivo import stream_xml
    from app.services.voice import connections
    from app.services.voice.events import FINAL

    conn = _connection(db, "plivo", token)
    params = await _params(request)
    call = db.get(VoiceCall, call_id)
    if call is None or call.application_id != conn.application_id or call.attempts != attempt \
            or call.status in FINAL:
        return _xml("<Response><Hangup/></Response>")
    sid = str(params.get("CallUUID") or "")[:128]
    if sid and call.provider_call_id != sid:
        call.provider_call_id = sid
        db.commit()
    return _xml(stream_xml(connections.stream_url("plivo", call_id)))


@router.post("/public/voice/{provider}/{token}/incoming", include_in_schema=False,
             dependencies=[Depends(rate_limit("voice_incoming", 120))])
async def provider_incoming(provider: str, token: str, request: Request, db: DB):
    """Twilio / Plivo: someone is calling one of the business's numbers. An AI agent answers over a stream."""
    from app.providers.voice.plivo import stream_xml
    from app.providers.voice.twilio import stream_twiml
    from app.services.voice import connections, receptionist

    conn = _connection(db, provider, token)
    params = await _params(request)
    if provider == "twilio":
        _twilio_signed(conn, connections.incoming_url(conn), params, request)
        sid = params.get("CallSid")
    else:
        sid = params.get("CallUUID")
    if not connections.inbound_is_real(conn, sid):
        return _xml('<Response><Hangup reason="rejected"/></Response>')
    call = receptionist.incoming_call(db, conn, to=params.get("To") or "", from_=params.get("From") or "", sid=sid)
    if call is None:
        return _xml("<Response><Reject/></Response>" if provider == "twilio" else
                    '<Response><Hangup reason="rejected"/></Response>')
    url = connections.stream_url(provider, call.id)
    return _xml(stream_twiml(url) if provider == "twilio" else stream_xml(url))


@router.websocket("/public/voice/exotel-in/{token}/ws")
async def exotel_inbound(websocket: WebSocket, token: str):
    """Exotel Voicebot applet: a call to one of the business's ExoPhones streams straight here; an AI agent
    answers it."""
    import asyncio

    from app.core.database import SessionLocal
    from app.services.voice import connections, receptionist
    from app.services.voice.exotel_stream import ExotelBridge
    from app.services.voice.wire import ExotelWire

    def lookup() -> bool:
        with SessionLocal() as db:
            return connections.by_token(db, "exotel", token) is not None

    if not await asyncio.to_thread(lookup):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    receive, send, close = _socket_io(websocket)
    w = ExotelWire()
    start = None
    for _ in range(20):  # "connected" comes first, then "start" with the call's numbers
        try:
            msg = await asyncio.wait_for(receive(), 15)
        except TimeoutError:
            msg = None
        if msg is None:
            break
        if w.parse(msg).kind == "start":
            start = msg
            break
    if start is None:
        await close()
        return
    e = w.parse(start)

    def create() -> str | None:
        with SessionLocal() as db:
            conn = connections.by_token(db, "exotel", token)
            if conn is None or not connections.inbound_is_real(conn, e.call_sid):
                return None
            call = receptionist.incoming_call(db, conn, to=str((e.params or {}).get("to") or ""),
                                              from_=str((e.params or {}).get("from") or ""), sid=e.call_sid)
            return call.id if call else None

    call_id = await asyncio.to_thread(create)
    if call_id is None:
        await send(w.stop(e.sid) or {})
        await close()
        return
    replay = [start]

    async def first_then_rest() -> dict | None:
        return replay.pop() if replay else await receive()

    await ExotelBridge(call_id, first_then_rest, send, close=close, wire=w).run()
    await close()


@router.post("/webhooks/voice/simulation", include_in_schema=False)
async def simulation_hook(request: Request, db: DB):
    """Signed test hook for simulated call events (development and automated tests)."""
    if settings.ENVIRONMENT == "production":
        raise NotFound()
    body = await request.body()
    if not hmac.compare_digest(request.headers.get("x-signature", ""), simulation_signature(body)):
        raise Unauthorized("Invalid signature", code="INVALID_SIGNATURE")
    p = json.loads(body)
    _store(db, "voice_simulation", p["event_id"], p)
    return {"received": True}
