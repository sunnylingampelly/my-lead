"""Exotel status callbacks -> call outcomes.

Exotel posts an "answered" event when the person picks up and a "terminal" event when the call ends, with the
final Status (completed, busy, no-answer, failed, canceled) and the talk time (ConversationDuration, or the
longest leg's OnCallDuration). What is said on the call happens over the stream (exotel_stream.py), not here.
"""
from sqlalchemy.orm import Session

from app.models.voice import VoiceCall
from app.services.voice import events

UNANSWERED = {"busy": "busy", "no-answer": "no_answer", "canceled": "no_answer", "failed": "failed"}


def handle(db: Session, call: VoiceCall, p: dict, event_id: str) -> bool:
    """Apply one Exotel status callback (normalised by providers.voice.exotel.parse_callback)."""
    status, event = p.get("status") or "", p.get("event") or ""
    if event == "answered" or (event != "terminal" and status in ("in-progress", "answered")):
        return events.apply(db, call, "answered", provider="exotel", provider_event_id=event_id,
                            answered_by=call.answered_by or "human")
    if status == "completed":
        seconds = int(p.get("talk_seconds") or 0)
        if seconds <= 0 and call.answered_at is None:
            return events.apply(db, call, "no_answer", provider="exotel", provider_event_id=event_id)
        return events.apply(db, call, "completed", provider="exotel", provider_event_id=event_id,
                            duration=max(seconds, 1), answered_by=call.answered_by or "human")
    if status in UNANSWERED:
        outcome = UNANSWERED[status]
        return events.apply(db, call, outcome, provider="exotel", provider_event_id=event_id, error_code=status,
                            error_message="Exotel couldn't connect the call" if outcome == "failed" else None)
    return False
