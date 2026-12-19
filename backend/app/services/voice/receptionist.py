"""Inbound AI receptionist: a business takes a dedicated US number, picks one of its AI agents (and optionally a
booking page), and calls to that number are answered by the agent, which can book meetings while on the call.

* Numbers come from the platform pool (country US, local first): taking one marks it "assigned" to the
  application, so outbound calls never use it; releasing it puts it back. In simulation mode a number is made up.
* Price: RECEPTIONIST_NUMBER_MONTHLY_USD per month from the wallet (converted to its currency), charged when the
  number is taken and every 30 days after (`renew_due`, daily beat). The Pro plan includes one number. A renewal
  the wallet can't cover pauses answering, tells the admins, and after RECEPTIONIST_GRACE_DAYS releases the number.
* Each receptionist has an inbound voice campaign (category "inbound", status "inbound", never dialled by the
  campaign runner) holding the agent snapshot: calls are VoiceCall rows of it, so call minutes, transcripts, AI
  summaries, CRM activity and wallet settlement work exactly as for outbound AI calls.
* Telnyx: an incoming call (call.initiated, direction incoming, no client_state yet) on one of these numbers is
  answered with our client_state; call.answered then starts Conversation Relay like an outbound AI call.
* Booking: the agent is given the next free times of the booking page and books with a marker
  `[BOOK|<start UTC ISO>|<name>|<email or ->]` that relay.py turns into a real booking (services/booking/public.py
  book_by_phone): the caller hears the confirmation (or that the time was just taken)."""
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Contact
from app.models.booking import BookingPage
from app.models.voice import PhoneNumber, VoiceAgent, VoiceCall, VoiceCampaign, VoiceReceptionist
from app.services import audit_service
from app.services.billing import plans
from app.utils.time import utcnow

log = get_logger(__name__)
COUNTRY = "US"
PERIOD = timedelta(days=30)
SLOTS_OFFERED = 12


def price_usd() -> Decimal:
    return Decimal(str(settings.RECEPTIONIST_NUMBER_MONTHLY_USD))


def out(db: Session, r: VoiceReceptionist) -> dict:
    agent = db.get(VoiceAgent, r.agent_id) if r.agent_id else None
    page = db.get(BookingPage, r.booking_page_id) if r.booking_page_id else None
    calls = db.scalar(select(VoiceCall.id).where(VoiceCall.campaign_id == r.campaign_id).limit(1)) \
        if r.campaign_id else None
    return {"id": r.id, "name": r.name, "number": r.number, "status": r.status,
            "agent": {"id": agent.id, "name": agent.name} if agent else None,
            "booking_page": {"id": page.id, "name": page.name} if page else None, "campaign_id": r.campaign_id,
            "has_calls": bool(calls), "included": r.included, "monthly_price": float(r.monthly_price or 0),
            "currency": r.currency, "paid_until": r.paid_until, "renewal_failed_at": r.renewal_failed_at,
            "created_at": r.created_at}


def meta(db: Session, ctx) -> dict:
    ctx.require(Perm.VOICE_READ)
    pro_used = _included_used(db, ctx.organization_id)
    return {"country": COUNTRY, "monthly_price_usd": float(price_usd()),
            "included_available": plans.has_feature(db, ctx.organization_id, "receptionist_number") and not pro_used,
            "live": COUNTRY in settings.VOICE_LIVE_COUNTRIES and settings.voice_live,
            "numbers_available": _pool(db, count=True) > 0 or not settings.voice_live}


def list_all(db: Session, ctx) -> list[VoiceReceptionist]:
    ctx.require(Perm.VOICE_READ)
    return list(db.scalars(select(VoiceReceptionist).where(VoiceReceptionist.application_id == ctx.application_id,
                                                           VoiceReceptionist.status != "lapsed")
                           .order_by(VoiceReceptionist.created_at)))


def get(db: Session, ctx, rid: str) -> VoiceReceptionist:
    r = db.get(VoiceReceptionist, rid) if rid else None
    if r is None or r.application_id != ctx.application_id:
        raise NotFound("Receptionist not found")
    return r


def _included_used(db: Session, organization_id: str) -> bool:
    return db.scalar(select(VoiceReceptionist.id).where(VoiceReceptionist.organization_id == organization_id,
                                                        VoiceReceptionist.included.is_(True),
                                                        VoiceReceptionist.status != "lapsed").limit(1)) is not None


def _pool(db: Session, count: bool = False):
    from app.services.voice import numbers

    q = select(PhoneNumber).where(PhoneNumber.status == "available", PhoneNumber.country == COUNTRY,
                                  PhoneNumber.kind == "local")
    rows = [p for p in db.scalars(q.order_by(PhoneNumber.created_at)) if numbers._usable(p.provider)]
    return len(rows) if count else rows


def _take_number(db: Session) -> PhoneNumber:
    from app.services.voice import numbers

    rows = _pool(db)
    if not rows and not settings.voice_live:
        numbers._fill_simulated(db, COUNTRY, "local", n=1)
        rows = _pool(db)
    # Keep at least one local number for outbound calls when the pool is small.
    if not rows or (len(rows) == 1 and settings.voice_live):
        raise ValidationFailed("No US numbers are available right now. We've been told and will add more; "
                               "please try again later.", code="NO_NUMBERS")
    p = db.scalar(select(PhoneNumber).where(PhoneNumber.id == rows[0].id).with_for_update())
    if p is None or p.status != "available":
        raise ValidationFailed("That number was just taken. Try again.", code="NO_NUMBERS")
    return p


def _check_agent(db: Session, ctx, agent_id: str | None) -> VoiceAgent:
    a = db.get(VoiceAgent, agent_id) if agent_id else None
    if a is None or a.application_id != ctx.application_id:
        raise ValidationFailed("Choose one of your AI agents", code="INVALID_REFERENCE", details={"field": "agent_id"})
    if a.status != "active":
        raise ValidationFailed("Turn the agent on first (finish and activate it)", code="AGENT_NOT_ACTIVE",
                               details={"field": "agent_id"})
    return a


def _check_page(db: Session, ctx, page_id: str | None) -> BookingPage | None:
    if not page_id:
        return None
    p = db.get(BookingPage, page_id)
    if p is None or p.application_id != ctx.application_id:
        raise ValidationFailed("Choose one of your booking pages", code="INVALID_REFERENCE",
                               details={"field": "booking_page_id"})
    return p


def _snapshot(db: Session, r: VoiceReceptionist, campaign: VoiceCampaign, agent: VoiceAgent, number: PhoneNumber,
              page: BookingPage | None) -> dict:
    from app.services.voice import script
    from app.services.voice.ai_results import _business_name

    snap = script.snapshot_agent(agent, number, campaign, _business_name(db, campaign))
    return {**snap, "direction": "inbound", "receptionist_id": r.id,
            "booking_page_id": page.id if page else None, "opt_out_keypress": False}


def _sync_campaign(db: Session, r: VoiceReceptionist, agent: VoiceAgent, page: BookingPage | None,
                   number: PhoneNumber) -> None:
    from app.services.voice import rules

    c = db.get(VoiceCampaign, r.campaign_id) if r.campaign_id else None
    _, currency = rules.price_per_minute(COUNTRY, ai=True)
    if c is None:
        c = VoiceCampaign(organization_id=r.organization_id, application_id=r.application_id,
                          name=f"Receptionist {r.number}"[:160], category="inbound", status="inbound",
                          message_type="ai_agent", agent_id=agent.id, provider=number.provider, audience={},
                          snapshot={}, recipient_count=0, excluded={}, currency=currency, launched_at=utcnow(),
                          opt_out_keypress=False, max_attempts=1, created_by_id=r.created_by_id)
        db.add(c)
        db.flush()
        r.campaign_id = c.id
    c.agent_id = agent.id
    c.snapshot = _snapshot(db, r, c, agent, number, page)


def _charge(db: Session, r: VoiceReceptionist, start: datetime) -> bool:
    from app.services.billing import subscriptions

    return subscriptions.charge_recurring(
        db, r.organization_id, key=f"receptionist:{r.id}:{start.isoformat(timespec='minutes')}", amount=price_usd(),
        currency="USD", description=f"AI receptionist number {r.number} (30 days)", application_id=r.application_id,
        reference_type="voice_receptionist", reference_id=r.id)


def create(db: Session, ctx, *, name: str, agent_id: str, booking_page_id: str | None) -> VoiceReceptionist:
    ctx.require(Perm.VOICE_WRITE)
    agent = _check_agent(db, ctx, agent_id)
    page = _check_page(db, ctx, booking_page_id)
    if settings.voice_live and COUNTRY not in settings.VOICE_LIVE_COUNTRIES:
        raise ValidationFailed("Live calls to the US aren't switched on yet", code="VOICE_NOT_LIVE")
    number = _take_number(db)
    included = plans.has_feature(db, ctx.organization_id, "receptionist_number") and \
        not _included_used(db, ctx.organization_id)
    now = utcnow()
    r = VoiceReceptionist(organization_id=ctx.organization_id, application_id=ctx.application_id,
                          name=(name or "").strip()[:120] or "Receptionist", phone_number_id=number.id,
                          number=number.number, agent_id=agent.id, booking_page_id=page.id if page else None,
                          status="active", included=included, monthly_price=0 if included else price_usd(),
                          currency="USD", paid_until=now + PERIOD, created_by_id=ctx.user.id)
    db.add(r)
    db.flush()
    if not included and not _charge(db, r, now):
        raise ValidationFailed(f"Add money to your wallet first: the number costs ${price_usd()} a month.",
                               code="INSUFFICIENT_BALANCE")
    number.status, number.organization_id, number.application_id = "assigned", ctx.organization_id, \
        ctx.application_id
    number.assigned_at = now
    _sync_campaign(db, r, agent, page, number)
    audit_service.record(db, "voice.receptionist_created", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="voice_receptionist", target_id=r.id,
                         summary=f"AI receptionist on {r.number}" + (" (included in Pro)" if included else ""))
    return r


def update(db: Session, ctx, rid: str, data: dict) -> VoiceReceptionist:
    ctx.require(Perm.VOICE_WRITE)
    r = get(db, ctx, rid)
    if r.status == "lapsed":
        raise ValidationFailed("This number was released", code="LAPSED")
    if data.get("name"):
        r.name = data["name"].strip()[:120] or r.name
    agent = _check_agent(db, ctx, data["agent_id"]) if data.get("agent_id") else db.get(VoiceAgent, r.agent_id)
    page = _check_page(db, ctx, data.get("booking_page_id")) if "booking_page_id" in data else \
        (db.get(BookingPage, r.booking_page_id) if r.booking_page_id else None)
    if agent is None:
        raise ValidationFailed("Choose one of your AI agents", code="INVALID_REFERENCE", details={"field": "agent_id"})
    r.agent_id, r.booking_page_id = agent.id, page.id if page else None
    if data.get("status") in ("active", "paused"):
        if data["status"] == "active" and r.renewal_failed_at is not None:
            raise ValidationFailed("Top up your wallet: the monthly fee is unpaid", code="INSUFFICIENT_BALANCE")
        r.status = data["status"]
    _sync_campaign(db, r, agent, page, db.get(PhoneNumber, r.phone_number_id))
    return r


def release(db: Session, r: VoiceReceptionist, *, actor_id: str | None = None, reason: str = "released") -> None:
    """Give the number back to the pool (calls to it are no longer answered for this business)."""
    p = db.get(PhoneNumber, r.phone_number_id)
    if p is not None and p.status == "assigned" and p.application_id == r.application_id:
        p.status, p.organization_id, p.application_id, p.released_at = "available", None, None, utcnow()
    r.status = "lapsed"
    audit_service.record(db, "voice.receptionist_released", actor_user_id=actor_id,
                         organization_id=r.organization_id, application_id=r.application_id,
                         target_type="voice_receptionist", target_id=r.id, summary=f"Released {r.number} ({reason})")


def delete(db: Session, ctx, rid: str) -> None:
    ctx.require(Perm.VOICE_WRITE)
    release(db, get(db, ctx, rid), actor_id=ctx.user.id)


def renew_due(db: Session, now: datetime | None = None) -> int:
    """Daily: charge numbers whose 30 days are up; pause unpaid ones, and release them after the grace period."""
    from app.core.permissions import Perm as P
    from app.services.forms.service import members_with
    from app.services.notification_service import notify

    now = now or utcnow()
    done = 0
    rows = list(db.scalars(select(VoiceReceptionist).where(VoiceReceptionist.status.in_(("active", "paused")),
                                                           VoiceReceptionist.paid_until <= now)))
    for r in rows:
        if r.included and plans.has_feature(db, r.organization_id, "receptionist_number"):
            r.paid_until = (r.paid_until or now) + PERIOD
        elif _charge(db, r, r.paid_until or now):
            r.included = False
            r.paid_until, r.renewal_failed_at = (r.paid_until or now) + PERIOD, None
            if r.status == "paused" and r.monthly_price is not None:
                r.status = "active"
            r.monthly_price = price_usd()
        elif r.renewal_failed_at is None:
            r.renewal_failed_at, r.status = now, "paused"
            for uid in members_with(db, r.organization_id, r.application_id, P.CAMPAIGNS_WRITE):
                notify(db, uid, type_="receptionist_unpaid", title=f"AI receptionist {r.number} paused",
                       body=f"The monthly fee couldn't be paid from your wallet. Top up within "
                            f"{settings.RECEPTIONIST_GRACE_DAYS} days to keep this number.",
                       link=f"/apps/{r.application_id}/voice/receptionist", level="warning",
                       organization_id=r.organization_id, application_id=r.application_id)
        elif r.renewal_failed_at <= now - timedelta(days=settings.RECEPTIONIST_GRACE_DAYS):
            release(db, r, reason="monthly fee unpaid")
        done += 1
        db.commit()
    return done


# ------------------------------------------------------------------ calls


def for_number(db: Session, number: str) -> VoiceReceptionist | None:
    return db.scalar(select(VoiceReceptionist).where(VoiceReceptionist.number == number,
                                                     VoiceReceptionist.status.in_(("active", "paused"))))


def can_answer(db: Session, r: VoiceReceptionist) -> str | None:
    """None when the receptionist may answer now; otherwise why not."""
    from app.services.billing import wallet as wl

    if r.status != "active" or not r.campaign_id or not r.agent_id:
        return "paused"
    w = wl.get_wallet(db, r.organization_id)
    if wl.available(db, w, r.application_id) <= 0:  # also when the workspace's "stop" budget is used up
        return "wallet_empty"
    return None


def _contact_for(db: Session, application_id: str, phone: str) -> Contact | None:
    return db.scalar(select(Contact).where(Contact.application_id == application_id, Contact.phone == phone)
                     .order_by(Contact.created_at).limit(1))


def incoming(db: Session, *, to: str, from_: str, ccid: str, api=None) -> VoiceCall | None:
    """Telnyx says a call is ringing on one of our numbers: answer it for the business (or hang up)."""
    from app.services.voice import telnyx_flow

    api = api or telnyx_flow.client()
    r = for_number(db, to)
    why = "unknown_number" if r is None else can_answer(db, r)
    if why is not None:
        log.info("receptionist_not_answering", to=to, reason=why)
        try:
            api.hangup(ccid, {})
        except Exception as exc:  # noqa: BLE001 - the caller just hears the call end
            log.info("receptionist_hangup_failed", error=str(exc)[:200])
        return None
    contact = _contact_for(db, r.application_id, from_)
    call = VoiceCall(organization_id=r.organization_id, application_id=r.application_id, campaign_id=r.campaign_id,
                     contact_id=contact.id if contact else None, to_phone=from_[:20], from_number=to[:20],
                     country=COUNTRY, status="ringing", provider="telnyx", provider_call_id=ccid, attempts=1,
                     agent_id=r.agent_id)
    db.add(call)
    db.flush()
    db.commit()
    try:
        api.answer(ccid, {"c": call.id, "a": call.attempts})
    except Exception as exc:  # noqa: BLE001
        log.warning("receptionist_answer_failed", call_id=call.id, error=str(exc)[:200])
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
        phone = parse_phone(call.to_phone, COUNTRY).e164 if call.to_phone else None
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
