"""Twilio and Plivo status callbacks -> call outcomes (Exotel's are in exotel_flow.py).

What is said on the call happens over the audio stream (exotel_stream.py); these callbacks only report progress:
ringing, answered, and how the call ended with its talk time.
* Twilio CallStatus: queued, initiated, ringing, in-progress, completed (CallDuration), busy, no-answer, canceled,
  failed.
* Plivo: the ring URL (CallStatus ringing), and the hangup URL with CallStatus completed (Duration), busy, failed,
  timeout, no-answer or cancel.
"""
from sqlalchemy.orm import Session

from app.models.voice import VoiceCall
from app.services.voice import events

UNANSWERED = {"busy": "busy", "no-answer": "no_answer", "no_answer": "no_answer", "timeout": "no_answer",
              "canceled": "no_answer", "cancel": "no_answer", "failed": "failed"}


def handle(db: Session, call: VoiceCall, p: dict, event_id: str, provider: str) -> bool:
    status = p.get("status") or ""
    if status == "ringing":
        return events.apply(db, call, "ringing", provider=provider, provider_event_id=event_id)
    if status in ("in-progress", "answered"):
        return events.apply(db, call, "answered", provider=provider, provider_event_id=event_id,
                            answered_by=call.answered_by or "human")
    if status == "completed":
        seconds = int(p.get("talk_seconds") or 0)
        if seconds <= 0 and call.answered_at is None:
            return events.apply(db, call, "no_answer", provider=provider, provider_event_id=event_id)
        return events.apply(db, call, "completed", provider=provider, provider_event_id=event_id,
                            duration=max(seconds, 1), answered_by=call.answered_by or "human")
    if status in UNANSWERED:
        outcome = UNANSWERED[status]
        return events.apply(db, call, outcome, provider=provider, provider_event_id=event_id,
                            error_code=p.get("error_code") or status,
                            error_message=f"{provider.title()} couldn't connect the call" if outcome == "failed"
                            else None)
    return False
