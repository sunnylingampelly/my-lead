"""What happens on a live Telnyx call, event by event (Call Control webhooks -> our next command).

Message calls:  answered -> answering-machine result -> (person: now | machine: after the beep) speak/play each
                script step -> "press 9" prompt (gather) -> goodbye -> hang up.
AI agent calls: answered -> answering-machine result -> person: start Conversation Relay (our WebSocket, see
                relay.py) | machine: hang up (never talk to a voicemail) -> relay ends -> transfer or hang up.
Every call:     hang-up -> final outcome, duration and price (events.apply).

Each command carries client_state {"c": call id, "a": attempt, "s": step}; Telnyx echoes it on the resulting
webhooks. Late events from an earlier attempt are ignored by the caller (tasks/voice.py); duplicates are
dropped by event id before we get here.
"""
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models import Contact
from app.models.voice import VoiceCall, VoiceCampaign
from app.providers.voice.base import TransientVoiceError
from app.providers.voice.telnyx import TelnyxRejected, TelnyxVoiceProvider, voice_for
from app.services.voice import events, rules, script

log = get_logger(__name__)

AMD_EVENTS = ("call.machine.detection.ended", "call.machine.premium.detection.ended")
GREETING_EVENTS = ("call.machine.greeting.ended", "call.machine.premium.greeting.ended")
MACHINE = ("machine", "fax_detected")
# hangup_cause -> our outcome when the call was never answered
UNANSWERED = {"user_busy": "busy", "call_rejected": "busy", "no_answer": "no_answer", "timeout": "no_answer",
              "originator_cancel": "no_answer", "normal_clearing": "no_answer"}


def client() -> TelnyxVoiceProvider:
    from app.services.email.render import public_url

    return TelnyxVoiceProvider(settings.TELNYX_API_KEY or "", settings.TELNYX_CONNECTION_ID or "",
                               public_url("/webhooks/voice/telnyx"))


def _ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def handle(db: Session, call: VoiceCall, p: dict, event_id: str, api: TelnyxVoiceProvider | None = None) -> bool:
    """Apply one Telnyx webhook to the call and send the next command. True if it changed anything."""
    ev = p.get("event") or ""
    ccid = p.get("ccid") or call.provider_call_id
    campaign = db.get(VoiceCampaign, call.campaign_id)
    snap = (campaign.snapshot if campaign else None) or {}
    ai_call = snap.get("message_type") == "ai_agent"
    state = {"c": call.id, "a": call.attempts}
    api = api or client()

    def cmd(fn, *args) -> bool:
        """Send a command; a call that already hung up or a Telnyx refusal is logged, never raised."""
        try:
            fn(*args)
            return True
        except (TelnyxRejected, TransientVoiceError) as exc:
            log.warning("telnyx_command_failed", call_id=call.id, webhook=ev, error=str(exc)[:200])
            return False

    if ev == "call.initiated":
        return events.apply(db, call, "ringing", provider="telnyx", provider_event_id=event_id)
    if ev == "call.answered":
        changed = events.apply(db, call, "answered", provider="telnyx", provider_event_id=event_id,
                               occurred_at=_ts(p.get("occurred_at")))
        if campaign is not None and (campaign.status == "test" or snap.get("direction") == "inbound") and changed:
            # Inbound (AI receptionist): a person called us, so the agent starts right away.
            # A test call rings your own phone and is dialled without answering-machine detection (it often takes
            # a person on an international line for a voicemail): the agent starts as soon as you pick up.
            call.answered_by = "human"
            _start(db, call, snap, ccid, api, cmd, state, ai_call)
        return changed
    if ev in AMD_EVENTS:
        machine = (p.get("result") or "") in MACHINE
        events.apply(db, call, "answered", provider="telnyx", provider_event_id=event_id,
                     answered_by="machine" if machine else "human")
        call.answered_by = "machine" if machine else "human"
        if machine and ai_call:
            cmd(api.hangup, ccid, state)  # an AI agent never talks to a voicemail greeting
        elif not machine:
            _start(db, call, snap, ccid, api, cmd, state, ai_call)
        return True  # machine + message call: wait for the beep (greeting ended)
    if ev in GREETING_EVENTS:
        if not ai_call and call.answered_by == "machine":
            _start(db, call, snap, ccid, api, cmd, state, ai_call)
        return True
    if ev in ("call.speak.ended", "call.playback.ended"):
        step = p.get("step")
        if step == "bye":
            cmd(api.hangup, ccid, state)
        elif isinstance(step, int):
            _step(db, call, snap, ccid, api, cmd, step + 1)
        return True
    if ev == "call.dtmf.received":
        digit = str(p.get("digit") or "")
        if digit == rules.OPT_OUT_DIGIT and p.get("step") != "g" and not ai_call:
            return _keypress(db, call, snap, ccid, api, cmd, digit, event_id)
        return False
    if ev == "call.gather.ended":
        digits = str(p.get("digits") or "")[:10]
        if digits:
            return _keypress(db, call, snap, ccid, api, cmd, digits, event_id)
        cmd(api.hangup, ccid, state)
        return True
    if ev in ("call.conversation_relay.ended", "call.conversation.ended"):  # Telnyx sends the first
        agent = snap.get("agent") or {}
        to = agent.get("transfer_number")
        # Only ever dial the number configured on the agent, and only when the agent asked for a hand-off.
        if call.handoff == "transfer" and to:
            cmd(api.transfer, ccid, to, call.from_number, {**state, "s": "transfer"})
        else:
            cmd(api.hangup, ccid, state)
        return True
    if ev == "call.hangup":
        return _hangup(db, call, p, event_id)
    return False


def _start(db, call, snap, ccid, api, cmd, state, ai_call) -> None:
    if ai_call:
        from app.services.voice import relay
        from app.services.voice.ai_results import _business_name
        from app.services.voice.script import agent_greeting

        campaign = db.get(VoiceCampaign, call.campaign_id)
        contact = db.get(Contact, call.contact_id) if call.contact_id else None
        from app.services.voice import ai

        values = ai.values_for(None, _business_name(db, campaign), contact)
        lang = snap.get("language") or "en-US"
        # Telnyx opens our WebSocket while this request is still in flight and the session there writes this call
        # row: commit first so it never waits on (or deadlocks with) this webhook's transaction.
        db.commit()
        cmd(api.start_relay, ccid, relay.ws_url(call.id), agent_greeting(snap, values),
            voice_for(lang, (snap.get("agent") or {}).get("voice") or snap.get("voice")), lang, {**state, "s": "ai"})
        return
    _step(db, call, snap, ccid, api, cmd, 0)


def _step(db, call, snap, ccid, api, cmd, i: int) -> None:
    """Run script step i (speak or play); after the last step, the opt-out prompt or hang up."""
    contact = db.get(Contact, call.contact_id) if call.contact_id else None
    sc = script.build(snap, contact, call.id)
    state = {"c": call.id, "a": call.attempts}
    if i < len(sc.steps):
        s = sc.steps[i]
        if s.kind == "play" and s.url:
            cmd(api.play, ccid, s.url, {**state, "s": i})
        else:
            cmd(api.speak, ccid, s.text or "", voice_for(s.language, s.voice), s.language, {**state, "s": i})
        return
    if sc.gather_prompt is not None:
        g = sc.gather_prompt
        cmd(api.gather, ccid, g.text or "", voice_for(g.language, g.voice), g.language, {**state, "s": "g"})
    else:
        cmd(api.hangup, ccid, state)


def _keypress(db, call, snap, ccid, api, cmd, digits: str, event_id: str) -> bool:
    events.apply(db, call, "keypress", provider="telnyx", provider_event_id=f"{event_id}:keypress", digits=digits)
    lang = snap.get("language") or "en-US"
    opted = digits == rules.OPT_OUT_DIGIT and snap.get("opt_out_keypress", True)
    line = "You will not receive further calls from us. Goodbye." if opted else "Goodbye."
    cmd(api.speak, ccid, line, voice_for(lang, snap.get("voice")), lang, {"c": call.id, "a": call.attempts, "s": "bye"})
    return True


def _hangup(db: Session, call: VoiceCall, p: dict, event_id: str) -> bool:
    """Final outcome of the attempt, with the talk time (answer -> hang-up) for billing."""
    cause = (p.get("hangup_cause") or "").lower()
    end = _ts(p.get("end_time")) or _ts(p.get("occurred_at"))
    answered = call.answered_at
    if answered is not None:
        duration = int(max(0, ((end - answered).total_seconds() if end else 0)))
        return events.apply(db, call, "completed", provider="telnyx", provider_event_id=event_id, occurred_at=end,
                            duration=max(duration, 1), answered_by=call.answered_by)
    outcome = UNANSWERED.get(cause, "failed")
    return events.apply(db, call, outcome, provider="telnyx", provider_event_id=event_id, occurred_at=end,
                        error_code=cause or None,
                        error_message=None if outcome != "failed" else f"Call ended: {cause or 'unknown reason'}")
