"""Live AI-agent calls over Telnyx Conversation Relay.

When the person answers, telnyx_flow starts Conversation Relay: Telnyx speaks the agent's greeting, transcribes
the person and connects to our WebSocket. Messages we receive: setup, prompt (voicePrompt, last), interrupt,
dtmf (digit), error. Messages we send: text (token, last) and end (handoffData). Ending the relay makes Telnyx
send call.conversation.ended; telnyx_flow then transfers the call (when the agent asked for a hand-off, recorded
in VoiceCall.handoff) or hangs up.

The session is transport-agnostic (receive/send callables) so it can be tested without a socket.
Database work runs in a thread so the event loop is never blocked.
"""
import asyncio
import json
from collections.abc import Awaitable, Callable

from sqlalchemy.exc import OperationalError

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models import Contact
from app.models.voice import VoiceCall, VoiceCampaign
from app.services.email import render, tokens
from app.services.voice import ai, events, rules
from app.utils.time import utcnow

log = get_logger(__name__)
FINAL = ("completed", "voicemail", "no_answer", "busy", "failed", "skipped")
OPT_OUT_LINE = "Understood. You won't receive further calls from us. Goodbye."
TIME_UP_LINE = "I'm afraid we're out of time for today. Someone from our team will follow up. Thank you, goodbye."
MAX_TURNS = 60

Receive = Callable[[], Awaitable[dict | None]]
Send = Callable[[dict], Awaitable[None]]


def ws_token(call_id: str) -> str:
    return tokens.make("vw", call_id)


def verify(call_id: str, token: str | None) -> bool:
    return bool(token) and tokens.read("vw", token or "") == call_id


def ws_url(call_id: str) -> str:
    base = render.public_url(f"/public/voice/agent/{call_id}/ws")
    base = "wss://" + base.split("://", 1)[1] if base.startswith("https://") else "ws://" + base.split("://", 1)[1]
    return f"{base}?token={ws_token(call_id)}"


def _retry(fn, *args):
    """Run a short DB step, once more if MariaDB picked it as a deadlock victim (a webhook touching the same call)."""
    try:
        return fn(*args)
    except OperationalError:
        return fn(*args)


def _load(call_id: str) -> dict | None:
    """Everything the session needs, read once at setup."""
    from app.services.voice.ai_results import _business_name

    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        if call is None or call.status in FINAL:
            return None
        campaign = db.get(VoiceCampaign, call.campaign_id)
        agent = (campaign.snapshot or {}).get("agent") if campaign else None
        if not agent:
            return None
        contact = db.get(Contact, call.contact_id) if call.contact_id else None
        values = ai.values_for(None, _business_name(db, campaign), contact)
        transcript = list(call.transcript or [])
        if not transcript:
            from app.services.voice.script import agent_greeting

            opening = agent_greeting(campaign.snapshot or {}, values)  # UAE: recording notice + AI disclosure
            transcript = [{"role": "assistant", "text": opening, "at": utcnow().isoformat()}]
            call.transcript = transcript
            db.commit()
        from app.services.voice import knowledge

        linked, search_bot = knowledge.linked(db, agent, campaign.application_id)
        if linked:
            agent = {**agent, "linked_knowledge": linked}
        snap = campaign.snapshot or {}
        if snap.get("direction") == "inbound":
            from app.services.voice import receptionist

            agent = {**agent, "inbound": True}
            if snap.get("booking_page_id"):
                agent["booking"] = receptionist.booking_info(db, snap["booking_page_id"]) or {
                    "name": "", "minutes": 0, "timezone": "UTC", "times": []}
        return {"agent": agent, "values": values, "transcript": transcript, "search_bot": search_bot}


def _book(call_id: str, page_id: str, start: str, name: str, email: str) -> tuple[bool, str, dict | None]:
    """Book during the call; also the refreshed free times for the rest of the conversation."""
    from app.services.voice import receptionist

    with SessionLocal() as db:
        ok, line = receptionist.book(db, call_id, page_id, start, name, email)
        return ok, line, receptionist.booking_info(db, page_id)


def _passages(bot_id: str, query: str) -> list[dict]:
    from app.services.voice import knowledge

    with SessionLocal() as db:
        return knowledge.passages(db, bot_id, query)


def _save(call_id: str, transcript: list[dict]) -> None:
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        if call is not None:
            call.transcript = list(transcript)
            db.commit()


def _set_handoff(call_id: str, value: str) -> None:
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        if call is not None:
            call.handoff = value
            db.commit()


def _opt_out(call_id: str) -> None:
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        if call is not None:
            events.apply(db, call, "keypress", provider=call.provider,
                         provider_event_id=f"{call.provider_call_id or call.id}:relay:dtmf:{rules.OPT_OUT_DIGIT}",
                         digits=rules.OPT_OUT_DIGIT)
            events.opt_out(db, call)
            db.commit()


class RelaySession:
    def __init__(self, call_id: str, receive: Receive, send: Send, streamer=None):
        self.call_id, self._receive, self._send = call_id, receive, send
        self.stream = streamer or ai.stream_reply
        self.agent: dict | None = None
        self.search_bot: str | None = None
        self.values: dict = {}
        self.transcript: list[dict] = []
        self.started = None
        self.ended = False
        self.turns = 0
        self._watchdog: asyncio.Task | None = None
        self._lock = asyncio.Lock()

    async def send(self, msg: dict) -> None:
        if not self.ended or msg.get("type") == "end":
            await self._send(msg)

    async def say(self, text: str) -> None:
        await self.send({"type": "text", "token": text, "last": True})

    async def end(self, reason: str, extra: dict | None = None) -> None:
        if self.ended:
            return
        if reason == "transfer":
            # Recorded before the relay ends, so the call.conversation.ended webhook transfers the call.
            await asyncio.to_thread(_set_handoff, self.call_id, "transfer")
        await self._send({"type": "end", "handoffData": json.dumps({"reason": reason, **(extra or {})})})
        self.ended = True

    def _turn(self, role: str, text: str) -> None:
        self.transcript.append({"role": role, "text": text, "at": utcnow().isoformat()})

    async def persist(self) -> None:
        await asyncio.to_thread(_retry, _save, self.call_id, self.transcript)

    # -------------------------------------------------------------- lifecycle

    async def run(self) -> None:
        try:
            while not self.ended:
                msg = await self._receive()
                if msg is None:
                    break
                await self.handle(msg)
        finally:
            if self._watchdog:
                self._watchdog.cancel()
            if self.transcript:
                try:
                    await self.persist()
                except Exception:  # noqa: BLE001
                    log.exception("relay_persist_failed", call_id=self.call_id)

    async def handle(self, msg: dict) -> None:
        t = msg.get("type")
        try:
            if t == "setup":
                await self.on_setup(msg)
            elif self.agent is None:
                return  # nothing before setup
            elif t == "prompt":
                if msg.get("last", True):
                    await self.on_prompt(str(msg.get("voicePrompt") or ""))
            elif t == "interrupt":
                self.on_interrupt(str(msg.get("utteranceUntilInterrupt") or msg.get("utterance") or ""))
            elif t == "dtmf":
                await self.on_dtmf(str(msg.get("digit") or ""))
            elif t == "error":
                log.warning("relay_error", call_id=self.call_id, description=str(msg.get("description"))[:300])
        except Exception:  # noqa: BLE001 - never crash the socket; end the call politely
            log.exception("relay_handler_failed", call_id=self.call_id, type=t)
            await self.say(ai.ERROR_LINE)
            await self.end("error")

    async def on_setup(self, msg: dict) -> None:
        data = await asyncio.to_thread(_retry, _load, self.call_id)
        if data is None:
            await self.end("unknown_call")
            return
        self.agent, self.values, self.transcript = data["agent"], data["values"], data["transcript"]
        self.search_bot = data.get("search_bot")
        self.started = utcnow()
        minutes = int(self.agent.get("max_call_minutes") or 5)
        self._watchdog = asyncio.create_task(self._time_limit(minutes * 60))

    async def _time_limit(self, seconds: float) -> None:
        await asyncio.sleep(seconds)
        async with self._lock:
            if not self.ended:
                self._turn("assistant", TIME_UP_LINE)
                await self.say(TIME_UP_LINE)
                await self.persist()
                await self.end("time_limit")

    async def on_prompt(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        async with self._lock:
            if self.ended:
                return
            self._turn("user", text)
            self.turns += 1
            if self.turns > MAX_TURNS:
                self._turn("assistant", TIME_UP_LINE)
                await self.say(TIME_UP_LINE)
                await self.persist()
                await self.end("time_limit")
                return
            messages = [{"role": x["role"], "content": x["text"]} for x in self.transcript]
            agent = self.agent
            if self.search_bot:
                agent = {**agent, "retrieved": await self._search(messages)}
            f = ai.MarkerFilter()
            spoken: list[str] = []
            outcome = "done"
            async for kind, value in self.stream(agent, messages, self.values):
                if kind == "text":
                    piece = f.feed(value)
                    if piece:
                        spoken.append(piece)
                        await self.send({"type": "text", "token": piece, "last": False})
                else:
                    outcome = kind
            rest = f.flush()
            booking = (self.agent or {}).get("booking") or {}
            if f.bookings and booking.get("page_id") and outcome not in ("refusal", "error"):
                start, name, email = f.bookings[-1]
                try:
                    _ok, line, fresh = await asyncio.to_thread(_book, self.call_id, booking["page_id"], start, name,
                                                              email)
                except Exception:  # noqa: BLE001 - never leave the caller in silence
                    log.exception("receptionist_booking_failed", call_id=self.call_id)
                    line, fresh = "I'm sorry, I couldn't book that. Someone from our team will call you.", None
                if fresh is not None:
                    self.agent = {**self.agent, "booking": fresh}
                rest += (" " if (spoken or rest) else "") + line
            if outcome in ("refusal", "error"):
                line = ai.REFUSAL_LINE if outcome == "refusal" else ai.ERROR_LINE
                rest += (" " if (spoken or rest) else "") + line
            if rest:
                spoken.append(rest)
            await self.send({"type": "text", "token": rest, "last": True})
            reply = "".join(spoken).strip()
            self._turn("assistant", reply)
            await self.persist()
            if outcome in ("refusal", "error"):
                await self.end(outcome)
            elif f.transfer and self.agent.get("transfer_number"):
                await self.end("transfer", {"transfer_to": self.agent["transfer_number"]})
            elif f.end or f.transfer:
                await self.end("completed")

    async def _search(self, messages: list[dict]) -> list[dict]:
        """This turn's passages from the linked training; nothing (rather than a slow reply) if search is slow."""
        from app.services.voice.knowledge import turn_query

        try:
            return await asyncio.wait_for(asyncio.to_thread(_passages, self.search_bot, turn_query(messages)), 3.0)
        except Exception:  # noqa: BLE001 - answer without passages rather than leave the caller waiting
            log.warning("voice_turn_search_failed", call_id=self.call_id)
            return []

    def on_interrupt(self, utterance: str) -> None:
        """The person spoke over the agent: keep only what was actually heard."""
        for turn in reversed(self.transcript):
            if turn["role"] == "assistant":
                heard = utterance.strip()
                turn["text"] = (heard + " …") if heard else "…"
                turn["interrupted"] = True
                break

    async def on_dtmf(self, digit: str) -> None:
        if digit != rules.OPT_OUT_DIGIT:
            return
        async with self._lock:
            self._turn("user", f"(pressed {digit})")
            self._turn("assistant", OPT_OUT_LINE)
            await asyncio.to_thread(_opt_out, self.call_id)
            await self.say(OPT_OUT_LINE)
            await self.persist()
            await self.end("opt_out")
