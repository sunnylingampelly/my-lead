"""Celery tasks for voice campaigns and provider callbacks."""
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.email import WebhookEvent
from app.models.voice import VoiceCall, VoiceCampaign
from app.utils.time import utcnow
from app.workers.celery_app import celery_app

log = get_logger(__name__)


def _continue_later(campaign_id: str, status: str) -> None:
    if settings.CELERY_TASK_ALWAYS_EAGER:
        return  # the local scheduler wakes campaigns whose calls are due
    if status.startswith("retry:"):
        continue_voice_campaign.apply_async(args=[campaign_id], countdown=min(int(status.split(":")[1]), 3600))
    elif status == "waiting":
        continue_voice_campaign.apply_async(args=[campaign_id], countdown=15)


@celery_app.task(name="app.tasks.voice.launch_voice_campaign", autoretry_for=(OperationalError,), retry_backoff=True,
                 max_retries=5)
def launch_voice_campaign(campaign_id: str) -> str:
    from app.services.voice.engine import launch

    status = launch(campaign_id)
    _continue_later(campaign_id, status)
    return status


@celery_app.task(name="app.tasks.voice.continue_voice_campaign", autoretry_for=(OperationalError,),
                 retry_backoff=True, max_retries=5)
def continue_voice_campaign(campaign_id: str) -> str:
    from app.services.voice.engine import run

    status = run(campaign_id)
    _continue_later(campaign_id, status)
    return status


@celery_app.task(name="app.tasks.voice.dispatch_due_voice_campaigns")
def dispatch_due_voice_campaigns() -> int:
    from app.services.voice.engine import dispatch_due

    return dispatch_due()


@celery_app.task(name="app.tasks.voice.resume_voice_campaigns")
def resume_voice_campaigns() -> int:
    from app.workers.dispatch import dispatch

    with SessionLocal() as db:
        rows = db.execute(select(VoiceCampaign.id, VoiceCampaign.status).where(
            VoiceCampaign.status.in_(("queued", "sending")))).all()
    for cid, status in rows:
        dispatch(launch_voice_campaign if status == "queued" else continue_voice_campaign, cid)
    return len(rows)


@celery_app.task(name="app.tasks.voice.process_voice_webhook", autoretry_for=(OperationalError,),
                 retry_backoff=True, max_retries=5)
def process_voice_webhook(webhook_event_id: str) -> str:
    from app.services.voice import events

    with SessionLocal() as db:
        w = db.get(WebhookEvent, webhook_event_id)
        if w is None or w.status in ("processed", "ignored"):
            return w.status if w else "missing"
        p = w.payload
        provider = w.provider.removeprefix("voice_")
        applied = False
        if provider == "telnyx" and p.get("inbound"):
            from app.services.voice import receptionist

            call = receptionist.incoming(db, to=p.get("to") or "", from_=p.get("from") or "", ccid=p.get("ccid") or "")
            applied = call is not None
        elif provider == "telnyx":
            from app.services.voice import telnyx_flow

            call = db.get(VoiceCall, p.get("call_ref"))
            if call is not None and int(p.get("attempt") or 0) != call.attempts:
                call = None  # a late event from an earlier attempt
            if call is not None:
                if p.get("ccid") and call.provider_call_id != p["ccid"]:
                    call.provider_call_id = str(p["ccid"])
                applied = telnyx_flow.handle(db, call, p, w.event_id)
        elif provider == "exotel":
            from app.services.voice import exotel_flow

            call = db.get(VoiceCall, p.get("call_ref"))
            if call is not None and p.get("attempt") is not None and int(p["attempt"]) != call.attempts:
                call = None  # a late event from an earlier attempt
            if call is not None and (call.provider != "exotel" or call.application_id != p.get("app_ref")):
                call = None  # another workspace's connection can't report on this call
            if call is not None:
                if p.get("sid") and not call.provider_call_id:
                    call.provider_call_id = str(p["sid"])
                applied = exotel_flow.handle(db, call, p, w.event_id)
        elif provider in ("twilio", "plivo"):
            from app.services.voice import status_flow

            call = db.get(VoiceCall, p.get("call_ref")) if p.get("call_ref") else None
            if call is not None and p.get("attempt") is not None and int(p["attempt"]) != call.attempts:
                call = None  # a late event from an earlier attempt
            if call is not None and (call.provider != provider or call.application_id != p.get("app_ref")):
                call = None
            if call is not None:
                if p.get("sid") and call.provider_call_id != p["sid"]:
                    call.provider_call_id = str(p["sid"])
                applied = status_flow.handle(db, call, p, w.event_id, provider)
        else:  # the simulator
            call = db.scalar(select(VoiceCall).where(VoiceCall.provider == provider,
                                                     VoiceCall.provider_call_id == str(p.get("call_id"))))
            type_ = p.get("type")
            if call is not None and type_:
                answered_by = p.get("answered_by")
                if answered_by and answered_by.startswith("machine"):
                    answered_by = "machine"
                elif answered_by:
                    answered_by = "human"
                applied = events.apply(db, call, type_, provider=provider, provider_event_id=w.event_id,
                                       duration=int(p["duration"]) if str(p.get("duration") or "").isdigit() else None,
                                       answered_by=answered_by, digits=p.get("digits"),
                                       error_code=str(p["error_code"]) if p.get("error_code") else None)
        w.status = "processed" if applied else "ignored"
        if not applied:
            w.error = "No matching call, unknown status or duplicate"
        w.processed_at = utcnow()
        ai_done = call is not None and call.agent_id and call.ai_processed_at is None and call.status in events.FINAL
        call_id = call.id if call is not None else None
        result = w.status
        db.commit()
    if ai_done:
        from app.workers.dispatch import dispatch

        dispatch(process_ai_call, call_id)
    return result


@celery_app.task(name="app.tasks.voice.process_ai_call", autoretry_for=(OperationalError,), retry_backoff=True,
                 max_retries=5)
def process_ai_call(call_id: str) -> str:
    """Extract the AI call's summary and outcomes and push them into the CRM."""
    from app.services.voice import ai_results

    return ai_results.process(call_id)


@celery_app.task(name="app.tasks.voice.sweep_ai_calls")
def sweep_ai_calls() -> int:
    """AI calls that finished but whose summary and CRM results are still missing (missed callbacks)."""
    from app.services.voice import ai_results

    return ai_results.sweep()


@celery_app.task(name="app.tasks.voice.renew_receptionist_numbers")
def renew_receptionist_numbers() -> int:
    """Retired: receptionists answer the business's own numbers, so there is no monthly fee (kept for queued runs)."""
    from app.services.voice import receptionist

    with SessionLocal() as db:
        return receptionist.renew_due(db)
