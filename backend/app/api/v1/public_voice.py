"""Public voice endpoints: recordings fetched by Telnyx, the Telnyx call webhook, the AI-agent WebSocket, the
Exotel status callback and audio stream, and the simulator hook.

Recording URLs carry HMAC-signed tokens bound to one recording. Telnyx webhooks are verified with Telnyx's Ed25519
signature (required whenever TELNYX_PUBLIC_KEY is set, and always in production), stored once by event id and
processed in the background (services/voice/telnyx_flow.py answers each event with the next call command).
"""
import hmac
import json

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from sqlalchemy import select

from app.api.deps import DB
from app.api.v1.public_email import simulation_signature
from app.core.config import settings
from app.core.errors import NotFound, Unauthorized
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
    """Exotel status callbacks (answered, terminal). Exotel doesn't sign them: the secret in the path is checked."""
    from app.providers.voice.exotel import parse_callback

    expected = settings.EXOTEL_WEBHOOK_SECRET or ("" if settings.ENVIRONMENT == "production" else "dev")
    if not expected or not hmac.compare_digest(secret.encode(), expected.encode()):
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
    _store(db, "voice_exotel", event_id, p)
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
