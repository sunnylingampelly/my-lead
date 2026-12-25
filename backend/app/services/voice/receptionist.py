"""Inbound AI agent: calls to one of the business's own numbers (from its connected Exotel, Plivo or Twilio account)
are answered by one of its AI agents, which can book meetings while on the call. There is no number fee: the
business pays its provider for the number and the call, and Lead Orbit charges per AI minute.

* Setting one up points the number at Lead Orbit: automatically for Twilio (the number's voice URL) and Plivo (a
  Lead Orbit application on the account); for Exotel the business adds a Voicebot applet with our stream URL in
  App Bazaar (the page shows the URL).
* Each one has an inbound voice campaign (category "inbound", status "inbound", never dialled by the campaign
  runner) holding the agent snapshot: calls are VoiceCall rows of it, so call minutes, transcripts, AI summaries,
  CRM activity and wallet settlement work exactly as for outbound AI calls.
* A call: Twilio/Plivo ask /public/voice/{provider}/{token}/incoming what to do (we answer with a stream to our
  WebSocket); Exotel opens /public/voice/exotel-in/{token}/ws directly. incoming_call() creates the call, and the
  stream bridge (exotel_stream.py) holds the conversation and records the talk time when it ends.
* Booking: the agent is given the next free times of the booking page and books with a marker
  `[BOOK|<start UTC ISO>|<name>|<email or ->]` that relay.py turns into a real booking (services/booking/public.py
  book_by_phone): the caller hears the confirmation (or that the time was just taken)."""
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Contact
from app.models.booking import BookingPage
from app.models.voice import VoiceAgent, VoiceCall, VoiceCallerId, VoiceCampaign, VoiceConnection, VoiceReceptionist
from app.services import audit_service
from app.utils.time import utcnow

log = get_logger(__name__)
SLOTS_OFFERED = 12
ACTIVE = ("active", "paused")
# A call still "ringing" after this long never reached the AI agent (the caller hung up first): it no longer holds a line.
RING_SECONDS = 120


def out(db: Session, r: VoiceReceptionist, show_setup: bool = True) -> dict:
    from app.services.voice import connections

    agent = db.get(VoiceAgent, r.agent_id) if r.agent_id else None
    page = db.get(BookingPage, r.booking_page_id) if r.booking_page_id else None
    n = db.get(VoiceCallerId, r.caller_id_id) if r.caller_id_id else None
    conn = db.get(VoiceConnection, n.connection_id) if n is not None and n.connection_id else None
    calls = db.scalar(select(VoiceCall.id).where(VoiceCall.campaign_id == r.campaign_id).limit(1)) \
        if r.campaign_id else None
    return {"id": r.id, "name": r.name, "number": r.number, "number_id": r.caller_id_id, "status": r.status,
            "provider": conn.provider if conn else None,
            "provider_name": connections.NAMES.get(conn.provider) if conn else None,
            "setup_url": connections.incoming_url(conn) if show_setup and conn is not None and conn.provider == "exotel"
            else None,
            "agent": {"id": agent.id, "name": agent.name} if agent else None,
            "booking_page": {"id": page.id, "name": page.name} if page else None, "campaign_id": r.campaign_id,
            "has_calls": bool(calls), "created_at": r.created_at}


def _in_use(db: Session, caller_id: str, except_id: str | None = None) -> bool:
    q = select(VoiceReceptionist.id).where(VoiceReceptionist.caller_id_id == caller_id,
                                           VoiceReceptionist.status.in_(ACTIVE))
    if except_id:
        q = q.where(VoiceReceptionist.id != except_id)
    return db.scalar(q.limit(1)) is not None


def meta(db: Session, ctx) -> dict:
    """The workspace's numbers an AI agent could answer (not already answered by another one)."""
    from app.services.voice import connections

    ctx.require(Perm.VOICE_READ)
    rows = db.scalars(select(VoiceCallerId).join(VoiceConnection, VoiceConnection.id == VoiceCallerId.connection_id)
                      .where(VoiceCallerId.application_id == ctx.application_id, VoiceCallerId.status == "active")
                      .order_by(VoiceCallerId.number))
    return {"live": settings.voice_live,
            "numbers": [{**connections.number_out(db, n), "available": not _in_use(db, n.id)} for n in rows]}


def list_all(db: Session, ctx) -> list[VoiceReceptionist]:
    ctx.require(Perm.VOICE_READ)
    return list(db.scalars(select(VoiceReceptionist).where(VoiceReceptionist.application_id == ctx.application_id,
                                                           VoiceReceptionist.status != "lapsed")
                           .order_by(VoiceReceptionist.created_at)))


def get(db: Session, ctx, rid: str) -> VoiceReceptionist:
    r = db.get(VoiceReceptionist, rid) if rid else None
    if r is None or r.application_id != ctx.application_id:
        raise NotFound("Inbound agent not found")
    return r


def _check_agent(db: Session, ctx, agent_id: str | None) -> VoiceAgent:
    a = db.get(VoiceAgent, agent_id) if agent_id else None
    if a is None or a.application_id != ctx.application_id:
        raise ValidationFailed("Choose one of your AI agents", code="INVALID_REFERENCE", details={"field": "agent_id"})
    if a.status != "active":
        raise ValidationFailed("Turn the agent on first (finish and activate it)", code="AGENT_NOT_ACTIVE",
                               details={"field": "agent_id"})
    from app.services.voice import speech

    if settings.voice_live and not speech.supported(a.language):
        raise ValidationFailed("Live calls in this agent's language aren't available yet. Set it to English, Hindi, "
                               "Tamil or Telugu.", code="LANGUAGE_UNSUPPORTED", details={"field": "agent_id"})
    return a


def _check_page(db: Session, ctx, page_id: str | None) -> BookingPage | None:
    if not page_id:
        return None
    p = db.get(BookingPage, page_id)
    if p is None or p.application_id != ctx.application_id:
        raise ValidationFailed("Choose one of your booking pages", code="INVALID_REFERENCE",
                               details={"field": "booking_page_id"})
    return p


def _check_number(db: Session, ctx, number_id: str | None, except_id: str | None = None) -> VoiceCallerId:
    n = db.get(VoiceCallerId, number_id) if number_id else None
    if n is None or n.application_id != ctx.application_id or not n.connection_id or n.status != "active":
        raise ValidationFailed("Choose one of your numbers (connect your provider under Your numbers first)",
                               code="INVALID_REFERENCE", details={"field": "number_id"})
    if _in_use(db, n.id, except_id):
        raise ValidationFailed("Another AI agent already answers this number", code="NUMBER_IN_USE",
                               details={"field": "number_id"})
    return n


def _snapshot(db: Session, r: VoiceReceptionist, campaign: VoiceCampaign, agent: VoiceAgent, number: VoiceCallerId,
              page: BookingPage | None) -> dict:
    from app.services.voice import script
    from app.services.voice.ai_results import _business_name

    snap = script.snapshot_agent(agent, number, campaign, _business_name(db, campaign))
    return {**snap, "direction": "inbound", "receptionist_id": r.id,
            "booking_page_id": page.id if page else None, "opt_out_keypress": False}


def _sync_campaign(db: Session, r: VoiceReceptionist, agent: VoiceAgent, page: BookingPage | None,
                   number: VoiceCallerId) -> None:
    from app.services.voice import rules

    c = db.get(VoiceCampaign, r.campaign_id) if r.campaign_id else None
    _, currency = rules.price_per_minute(number.country, ai=True)
    if c is None:
        c = VoiceCampaign(organization_id=r.organization_id, application_id=r.application_id,
                          name=f"Inbound {r.number}"[:160], category="inbound", status="inbound",
                          message_type="ai_agent", agent_id=agent.id, provider=number.provider, audience={},
                          snapshot={}, recipient_count=0, excluded={}, currency=currency, launched_at=utcnow(),
                          opt_out_keypress=False, max_attempts=1, created_by_id=r.created_by_id)
        db.add(c)
        db.flush()
        r.campaign_id = c.id
    c.agent_id, c.provider, c.currency = agent.id, number.provider, currency
    c.snapshot = _snapshot(db, r, c, agent, number, page)


def create(db: Session, ctx, *, name: str, agent_id: str, booking_page_id: str | None,
           number_id: str | None = None) -> tuple[VoiceReceptionist, str | None]:
    """Returns the inbound agent and a set-up note for the business (Exotel: where to paste our URL), if any."""
    from app.services.voice import connections

    ctx.require(Perm.VOICE_WRITE)
    agent = _check_agent(db, ctx, agent_id)
    page = _check_page(db, ctx, booking_page_id)
    number = _check_number(db, ctx, number_id)
    r = VoiceReceptionist(organization_id=ctx.organization_id, application_id=ctx.application_id,
                          name=(name or "").strip()[:120] or "Inbound agent", caller_id_id=number.id,
                          number=number.number, agent_id=agent.id, booking_page_id=page.id if page else None,
                          status="active", included=False, created_by_id=ctx.user.id)
    db.add(r)
    db.flush()
    _sync_campaign(db, r, agent, page, number)
    note = connections.configure_inbound(db, number)
    audit_service.record(db, "voice.receptionist_created", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="voice_receptionist", target_id=r.id, summary=f"AI agent answers {r.number}")
    return r, note


def update(db: Session, ctx, rid: str, data: dict) -> VoiceReceptionist:
    ctx.require(Perm.VOICE_WRITE)
    r = get(db, ctx, rid)
    if r.status == "lapsed":
        raise ValidationFailed("This number was removed", code="LAPSED")
    if data.get("name"):
        r.name = data["name"].strip()[:120] or r.name
    agent = _check_agent(db, ctx, data["agent_id"]) if data.get("agent_id") else db.get(VoiceAgent, r.agent_id)
    page = _check_page(db, ctx, data.get("booking_page_id")) if "booking_page_id" in data else \
        (db.get(BookingPage, r.booking_page_id) if r.booking_page_id else None)
    if agent is None:
        raise ValidationFailed("Choose one of your AI agents", code="INVALID_REFERENCE", details={"field": "agent_id"})
    r.agent_id, r.booking_page_id = agent.id, page.id if page else None
    if data.get("status") in ("active", "paused"):
        r.status = data["status"]
    number = db.get(VoiceCallerId, r.caller_id_id) if r.caller_id_id else None
    if number is None:
        raise ValidationFailed("This number was removed", code="LAPSED")
    _sync_campaign(db, r, agent, page, number)
    return r


def release(db: Session, r: VoiceReceptionist, *, actor_id: str | None = None, reason: str = "removed") -> None:
    """Stop answering the number (the number itself stays in the provider account and can be answered again)."""
    r.status = "lapsed"
    r.caller_id_id = None
    audit_service.record(db, "voice.receptionist_released", actor_user_id=actor_id,
                         organization_id=r.organization_id, application_id=r.application_id,
                         target_type="voice_receptionist", target_id=r.id,
                         summary=f"AI agent stopped answering {r.number} ({reason})")


def delete(db: Session, ctx, rid: str) -> None:
    ctx.require(Perm.VOICE_WRITE)
    release(db, get(db, ctx, rid), actor_id=ctx.user.id)


def renew_due(db: Session, now=None) -> int:
    """Kept for the daily beat entry: there are no number fees any more."""
    return 0


# ------------------------------------------------------------------ calls


def for_number(db: Session, number: str, connection_id: str | None = None) -> VoiceReceptionist | None:
    q = select(VoiceReceptionist).where(VoiceReceptionist.number == number, VoiceReceptionist.status.in_(ACTIVE))
    if connection_id:
        q = q.join(VoiceCallerId, VoiceCallerId.id == VoiceReceptionist.caller_id_id).where(
            VoiceCallerId.connection_id == connection_id)
    return db.scalar(q.limit(1))


def can_answer(db: Session, r: VoiceReceptionist) -> str | None:
    """None when the agent may answer now; otherwise why not."""
    from app.models import Application
    from app.services.agency.lifecycle import ON_HOLD
    from app.services.billing import wallet as wl

    if r.status != "active" or not r.campaign_id or not r.agent_id:
        return "paused"
    number = db.get(VoiceCallerId, r.caller_id_id) if r.caller_id_id else None
    if number is not None and number.status != "active":  # e.g. a bought number whose monthly rent is unpaid
        return "number_paused"
    app = db.get(Application, r.application_id)
    if app is None or app.client_status in ON_HOLD:  # a paused or archived agency client
        return "client_on_hold"
    w = wl.get_wallet(db, r.organization_id)
    if wl.available(db, w, r.application_id) <= 0:  # also when the workspace's "stop" budget is used up
        return "wallet_empty"
    return None


def live_calls(db: Session, application_id: str) -> int:
    """Incoming AI calls in progress in this workspace now (any of its numbers)."""
    from app.services.voice import events

    now = utcnow()
    campaigns = select(VoiceReceptionist.campaign_id).where(VoiceReceptionist.application_id == application_id,
                                                            VoiceReceptionist.campaign_id.is_not(None))
    return db.scalar(select(func.count()).select_from(VoiceCall).where(
        VoiceCall.campaign_id.in_(campaigns),
        or_((VoiceCall.status == "in_progress")
            & (VoiceCall.created_at >= now - timedelta(seconds=events.MAX_TALK_SECONDS + 300)),
            VoiceCall.status.in_(("dialing", "ringing")) & (VoiceCall.created_at >= now - timedelta(seconds=RING_SECONDS))),
    )) or 0


def line_free(db: Session, r: VoiceReceptionist, number: VoiceCallerId | None) -> str | None:
    """None when one more call may be answered now; otherwise why not. At most VOICE_MAX_INBOUND_CALLS at once per
    workspace, and the wallet must cover VOICE_INBOUND_RESERVE_MINUTES for each live call and this one: calls are
    billed when they end, so without this a burst of calls could take the wallet far below zero.
    Locks the workspace row until the caller commits, so two calls arriving together are counted one after the other."""
    from app.models import Application
    from app.services.billing import wallet as wl
    from app.services.voice import rules

    db.execute(select(Application.id).where(Application.id == r.application_id).with_for_update())
    live = live_calls(db, r.application_id)
    if live >= settings.VOICE_MAX_INBOUND_CALLS:
        return "line_busy"
    country = number.country if number else None
    unit, currency = rules.price_per_minute(country, ai=True)
    if number is not None and number.provider == "vobiz" and currency == "INR":
        unit += float(settings.VOICE_NUMBER_MINUTE_INR)
    w = wl.get_wallet(db, r.organization_id)
    reserve = wl.convert(unit * settings.VOICE_INBOUND_RESERVE_MINUTES * (live + 1), currency, w.currency)
    if wl.available(db, w, r.application_id) < reserve:
        return "wallet_low"
    return None


def _contact_for(db: Session, application_id: str, phone: str) -> Contact | None:
    return db.scalar(select(Contact).where(Contact.application_id == application_id, Contact.phone == phone)
                     .order_by(Contact.created_at).limit(1))


def _e164(raw: str | None, country: str | None) -> str:
    from app.utils.contact_normalize import InvalidValue, parse_phone

    try:
        parsed = parse_phone(raw, country)
    except InvalidValue:
        parsed = None
    return parsed.e164 if parsed else str(raw or "")[:20]


def incoming_call(db: Session, conn: VoiceConnection, *, to: str, from_: str, sid: str | None) -> VoiceCall | None:
    """Someone is calling one of the business's numbers: the call to answer, or None (not answered)."""
    region = "IN" if conn.provider == "exotel" else None
    to_n, from_n = _e164(to, region), _e164(from_, region)
    r = for_number(db, to_n, conn.id)
    if r is None and not to:  # the provider didn't say which number was called: fine if only one is answered
        rows = list(db.scalars(select(VoiceReceptionist).join(
            VoiceCallerId, VoiceCallerId.id == VoiceReceptionist.caller_id_id).where(
            VoiceCallerId.connection_id == conn.id, VoiceReceptionist.status.in_(ACTIVE)).limit(2)))
        r = rows[0] if len(rows) == 1 else None
    why = "unknown_number" if r is None else can_answer(db, r)
    if why is not None or r is None:
        log.info("inbound_not_answering", provider=conn.provider, reason=why)
        return None
    number = db.get(VoiceCallerId, r.caller_id_id) if r.caller_id_id else None
    why = line_free(db, r, number)
    if why is not None:
        db.rollback()  # release the workspace lock
        log.info("inbound_not_answering", provider=conn.provider, reason=why)
        return None
    contact = _contact_for(db, r.application_id, from_n)
    call = VoiceCall(organization_id=r.organization_id, application_id=r.application_id, campaign_id=r.campaign_id,
                     contact_id=contact.id if contact else None, to_phone=from_n[:20], from_number=to_n[:20],
                     country=number.country if number else None, status="ringing", provider=conn.provider,
                     provider_call_id=(sid or "")[:128] or None, attempts=1, agent_id=r.agent_id)
    db.add(call)
    db.commit()
    return call


# ------------------------------------------------------------------ booking during a call


def booking_info(db: Session, page_id: str | None) -> dict | None:
    """What the agent may offer: the page and its next free times (in the business's time zone)."""
    from app.services.booking import public
    from app.services.booking.service import page_tz

    page = db.get(BookingPage, page_id) if page_id else None
    if page is None or not page.enabled:
        return None
    tz = page_tz(db, page)
    found = public.visitor_slots(db, page, start=None, days=min(page.max_days_ahead, 14), tz_name=tz)
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(tz)
    times = []
    for iso_list in found["days"].values():
        for iso in iso_list:
            dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
            times.append({"start": iso, "label": dt.astimezone(zone).strftime("%A %d %B, %I:%M %p").replace(" 0", " ")})
            if len(times) >= SLOTS_OFFERED:
                break
        if len(times) >= SLOTS_OFFERED:
            break
    q = page.questions or {}
    return {"page_id": page.id, "name": page.name, "minutes": page.duration_minutes, "timezone": tz,
            "email_required": q.get("email", "required") == "required", "times": times}


def book(db: Session, call_id: str, page_id: str, start: str, name: str, email: str | None) -> tuple[bool, str]:
    """(booked?, the sentence the caller hears)."""
    from app.core.errors import Conflict
    from app.services.booking import public
    from app.services.booking.service import page_tz

    call = db.get(VoiceCall, call_id)
    page = db.get(BookingPage, page_id)
    if call is None or page is None:
        return False, "I'm sorry, I can't book that right now. Someone from our team will call you back."
    try:
        when = datetime.fromisoformat(start.replace("Z", "+00:00"))
    except ValueError:
        return False, "Sorry, I didn't get the time right. Which of those times works for you?"
    email = (email or "").strip()
    email = None if email in ("", "-") else email
    from app.utils.contact_normalize import InvalidValue, parse_phone

    try:  # caller IDs can be withheld or odd: book without the number rather than fail
        phone = parse_phone(call.to_phone, call.country or "US").e164 if call.to_phone else None
    except (InvalidValue, ValueError):
        phone = None
    try:
        result = public.book_by_phone(db, page, start=when, name=name.strip() or "Caller", phone=phone,
                                      email=email, timezone=page_tz(db, page))
        b = result.booking
        if b is not None and not call.contact_id:
            call.contact_id = b.contact_id
        db.commit()
    except (Conflict, ValidationFailed, NotFound) as exc:
        db.rollback()
        code = getattr(exc, "code", "")
        if code == "SLOT_TAKEN" or isinstance(exc, Conflict):
            return False, "I'm sorry, that time was just taken. Shall I suggest another time?"
        if "email" in str(exc).lower():
            return False, "I'll need your email address to confirm the booking. What is it?"
        return False, "I'm sorry, I couldn't book that time. Shall we try another?"
    from app.services.calendar import events as calendar_events
    from app.tasks.booking import send_booking_email
    from app.workers.dispatch import dispatch

    for bid, kind in result.emails:
        dispatch(send_booking_email, bid, kind)
    calendar_events.queue(db, b)
    from zoneinfo import ZoneInfo

    label = b.start_at.astimezone(ZoneInfo(page_tz(db, page))).strftime("%A %d %B at %I:%M %p").replace(" 0", " ")
    tail = " I've emailed you the details." if b.email else ""
    return True, f"You're booked for {label}.{tail}"
