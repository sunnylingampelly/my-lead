"""Buying phone numbers inside Lead Orbit (next to connecting the business's own Exotel, Plivo or Twilio account).

* Lead Orbit's Vobiz master account (VOBIZ_AUTH_ID / VOBIZ_AUTH_TOKEN) creates one sub-account per workspace: a
  managed VoiceConnection (provider "vobiz") whose credentials the business never sees.
* KYC first, as Indian rules require for every number: the business opens Vobiz's hosted page (PAN + Aadhaar via
  DigiLocker for a person or sole proprietor, PAN + GSTIN for a company) and comes back; the status is read from
  Vobiz. Numbers can be bought only once it is verified.
* Buying: the number is bought on the master account and assigned to the sub-account. The first 30 days are
  charged to the wallet at once (Vobiz's monthly fee x VOICE_NUMBER_MARKUP); if the wallet can't pay, nothing is
  bought. renew_due() charges every 30 days; an unpaid number is paused (no calls, no answering), the admins are
  told, and it is released after VOICE_NUMBER_GRACE_DAYS.
* Calls on a bought number cost the AI rate plus VOICE_NUMBER_MINUTE_INR a minute (rules.call_price), since Vobiz
  bills Lead Orbit for them.
* Simulation (calls not live, or no Vobiz keys): made-up numbers, KYC approved at once, nothing bought, the wallet
  is still charged so billing can be tried end to end.
"""
import math
import secrets
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import crypto
from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models.voice import VoiceCallerId, VoiceConnection, VoiceReceptionist
from app.services import audit_service
from app.utils.time import utcnow

log = get_logger(__name__)
PERIOD = timedelta(days=30)
CURRENCY = "INR"
MIN_PRICE = Decimal("499")
BUSINESS_TYPES = {
    "individual": "Individual",
    "proprietorship": "Sole proprietor",
    "partnership": "Partnership firm",
    "llp": "LLP",
    "private_limited": "Private limited company",
    "public_limited": "Public limited company",
    "trust": "Trust",
    "society": "Society",
    "huf": "HUF",
    "government": "Government body",
}
# What the business needs to hand for each kind of KYC (shown before it starts).
NEEDS = {"individual": "PAN and Aadhaar (through DigiLocker)", "proprietorship": "PAN and Aadhaar (through DigiLocker)"}
NEEDS_COMPANY = "Company PAN and GSTIN"
_SIM_REGIONS = ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune")


def _partner():
    from app.providers.voice.vobiz import VobizPartner

    return VobizPartner(settings.VOBIZ_AUTH_ID or "", settings.VOBIZ_AUTH_TOKEN or "")


def _simulated() -> bool:
    return not settings.vobiz_live


def managed(db: Session, application_id: str) -> VoiceConnection | None:
    return db.scalar(select(VoiceConnection).where(VoiceConnection.application_id == application_id,
                                                   VoiceConnection.managed.is_(True)))


def price_for(monthly_fee) -> Decimal:
    """Lead Orbit's monthly price for a number Vobiz charges `monthly_fee` (INR) for: x markup, up to the next 99."""
    try:
        fee = Decimal(str(monthly_fee or 0))
    except ArithmeticError:
        fee = Decimal(0)
    raw = fee * Decimal(str(settings.VOICE_NUMBER_MARKUP))
    return max(MIN_PRICE, Decimal(math.ceil(raw / 100) * 100 - 1))


# ------------------------------------------------------------------ status and KYC


def _open() -> bool:
    """Buying is offered: for real with Vobiz keys and live calls; simulated only outside production (a simulated
    number still costs wallet money, so production never sells made-up numbers)."""
    return settings.vobiz_live or (not settings.voice_live and settings.ENVIRONMENT != "production")


def _require_open() -> None:
    if not _open():
        raise ValidationFailed("Buying numbers isn't switched on yet. Connect your own provider account instead.",
                               code="SHOP_UNAVAILABLE")


def status(db: Session, ctx) -> dict:
    ctx.require(Perm.VOICE_READ)
    conn = managed(db, ctx.application_id)
    ready = _open()
    return {"available": ready, "simulated": _simulated(), "connection_id": conn.id if conn else None,
            "kyc_status": (conn.kyc_status if conn else None) or "not_started",
            "business_type": conn.kyc_business_type if conn else None,
            "business_types": [{"key": k, "label": v, "needs": NEEDS.get(k, NEEDS_COMPANY)}
                               for k, v in BUSINESS_TYPES.items()],
            "minute_extra": float(settings.VOICE_NUMBER_MINUTE_INR), "currency": CURRENCY,
            "grace_days": settings.VOICE_NUMBER_GRACE_DAYS}


def _return_url(ctx) -> str:
    from app.services.agency import brand as brand_links

    return f"{brand_links.frontend_base(ctx.organization_id)}/apps/{ctx.application_id}/voice/numbers?kyc=done"


def _provider_errors() -> tuple:
    from app.providers.voice.base import TransientVoiceError
    from app.providers.voice.twilio import ProviderAuthError

    return (TransientVoiceError, ValueError, ProviderAuthError)


def _is_sim(conn: VoiceConnection) -> bool:
    """A sub-account made up in simulation (never at Vobiz)."""
    return (conn.account_ref or "").startswith("SA_SIM")


def _unavailable(exc: Exception) -> ValidationFailed:
    log.warning("vobiz_unavailable", error=type(exc).__name__, detail=str(exc)[:200])
    return ValidationFailed("Our telecom partner couldn't be reached just now. Try again in a minute.",
                            code="PROVIDER_UNAVAILABLE")


def _account_email() -> str:
    """The sub-account's login at Vobiz: a Lead Orbit address, so only Lead Orbit can ever sign in to it."""
    return f"numbers+{secrets.token_hex(6)}@{settings.VOBIZ_ACCOUNT_EMAIL_DOMAIN}"


def start_kyc(db: Session, ctx, *, business_type: str, email: str | None = None) -> dict:
    """Create the workspace's sub-account if needed and return the link to Vobiz's KYC page (None when done)."""
    from app.models import Application

    ctx.require(Perm.VOICE_WRITE)
    if business_type not in BUSINESS_TYPES:
        raise ValidationFailed("Choose what kind of business you are", code="INVALID_BUSINESS_TYPE")
    _require_open()
    # One sub-account per workspace, even when two people start at once.
    app = db.scalar(select(Application).where(Application.id == ctx.application_id).with_for_update())
    conn = managed(db, ctx.application_id)
    if conn is not None and _is_sim(conn) and not _simulated():
        # Tried in test mode first: its made-up numbers go, and a real sub-account is made below.
        for n in list(db.scalars(select(VoiceCallerId).where(VoiceCallerId.connection_id == conn.id))):
            release(db, n, actor_id=ctx.user.id, reason="test-mode number removed when going live")
        db.delete(conn)
        db.flush()
        conn = None
    if conn is None:
        if _simulated():
            sub_id, token = f"SA_SIM{secrets.token_hex(6).upper()}", secrets.token_urlsafe(24)
        else:
            try:
                sub_id, token = _partner().create_sub_account(
                    f"Lead Orbit - {app.name if app else ctx.application_id}", _account_email(), business_type)
            except _provider_errors() as exc:
                raise _unavailable(exc) from exc
        conn = VoiceConnection(organization_id=ctx.organization_id, application_id=ctx.application_id,
                               provider="vobiz", label="Numbers from Lead Orbit",
                               credentials=crypto.encrypt_json({"auth_id": sub_id, "auth_token": token}),
                               account_ref=sub_id[:80], webhook_token=secrets.token_urlsafe(32), status="active",
                               managed=True, kyc_status="not_started", kyc_business_type=business_type,
                               created_by_id=ctx.user.id)
        db.add(conn)
        db.commit()  # the sub-account's token is only given once: keep it even if the next step fails
    if conn.kyc_status == "verified":
        return {"url": None, "kyc_status": "verified"}
    if _simulated():
        conn.kyc_status, conn.kyc_checked_at = "verified", utcnow()
        url = None
    else:
        try:
            url = _partner().kyc_session(conn.account_ref, _return_url(ctx))
        except _provider_errors() as exc:
            raise _unavailable(exc) from exc
        conn.kyc_status = "pending"
    audit_service.record(db, "voice.kyc_started", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=ctx.application_id, target_type="voice_connection", target_id=conn.id,
                         summary=f"Started KYC for buying numbers ({BUSINESS_TYPES[business_type]})")
    return {"url": url, "kyc_status": conn.kyc_status}


def refresh_kyc(db: Session, conn: VoiceConnection) -> str:
    """Read the KYC result from Vobiz (after the business comes back from its page, or when it asks)."""
    if _simulated() or _is_sim(conn) or conn.kyc_status == "verified":
        return conn.kyc_status or "not_started"
    try:
        st = _partner().kyc_status(conn.account_ref)
    except _provider_errors() as exc:
        log.info("vobiz_kyc_status_failed", connection_id=conn.id, error=str(exc)[:200])
        return conn.kyc_status or "pending"
    overall = str(st.get("overall_status") or "").lower()
    if overall in ("rejected", "failed"):
        conn.kyc_status = "rejected"
    elif overall in ("verified", "approved", "completed"):
        conn.kyc_status = "verified"
    elif conn.kyc_status != "not_started" or overall in ("pending", "in_progress", "submitted"):
        conn.kyc_status = "pending"
    conn.kyc_checked_at = utcnow()
    return conn.kyc_status


def check_kyc(db: Session, ctx) -> dict:
    ctx.require(Perm.VOICE_READ)
    conn = managed(db, ctx.application_id)
    if conn is not None:
        refresh_kyc(db, conn)
    return status(db, ctx)


# ------------------------------------------------------------------ finding and buying numbers


def _sim_inventory(q: str | None) -> list[dict]:
    rows = []
    for i in range(30):
        tail = f"{(7_100_000 + i * 4_123) % 10_000_000:07d}"
        rows.append({"e164": f"+9180{(i % 9) + 1}{tail}"[:13], "region": _SIM_REGIONS[i % len(_SIM_REGIONS)],
                     "monthly_fee": 430, "currency": CURRENCY})
    return [r for r in rows if not q or q in r["e164"]]


def _inventory(q: str | None) -> list[dict]:
    if _simulated():
        return _sim_inventory(q)
    try:
        return _partner().inventory("IN", q)
    except _provider_errors() as exc:
        raise ValidationFailed("Numbers couldn't be listed just now. Try again in a minute.",
                               code="PROVIDER_UNAVAILABLE") from exc


def _taken(db: Session, application_id: str, number: str) -> bool:
    """Already this workspace's number; in simulation, any workspace's (the made-up list can't know). Live, Vobiz's
    inventory lists only free numbers."""
    q = select(VoiceCallerId.id).where(VoiceCallerId.number == number)
    if not _simulated():
        q = q.where(VoiceCallerId.application_id == application_id)
    return db.scalar(q.limit(1)) is not None


def search(db: Session, ctx, q: str | None = None) -> list[dict]:
    ctx.require(Perm.VOICE_READ)
    q = "".join(c for c in (q or "") if c.isdigit())[:10] or None
    rows = [r for r in _inventory(q) if not _taken(db, ctx.application_id, r["e164"])][:12]
    return [{"number": r["e164"], "region": r.get("region") or "", "monthly_price": float(price_for(r.get("monthly_fee"))),
             "currency": CURRENCY} for r in rows]


def _ready(db: Session, ctx) -> VoiceConnection:
    conn = managed(db, ctx.application_id)
    if conn is not None and conn.kyc_status == "pending":
        refresh_kyc(db, conn)
    if conn is None or conn.kyc_status != "verified" or (_is_sim(conn) and not _simulated()):
        raise ValidationFailed("Finish KYC first: Indian rules require it for every phone number.",
                               code="KYC_REQUIRED")
    return conn


def _charge(db: Session, n: VoiceCallerId, start: datetime) -> bool:
    from app.services.billing import subscriptions

    return subscriptions.charge_recurring(
        db, n.organization_id, key=f"voice_number:{n.id}:{start.isoformat(timespec='minutes')}",
        amount=Decimal(str(n.monthly_price)), currency=n.currency or CURRENCY,
        description=f"Phone number {n.number} (30 days)", application_id=n.application_id,
        reference_type="voice_caller_id", reference_id=n.id)


def _next_period(paid_until: datetime | None, now: datetime) -> datetime:
    """30 days on from the last paid date; after a long gap (e.g. the job was down) from now, not back-to-back."""
    nxt = (paid_until or now) + PERIOD
    return nxt if nxt > now else now + PERIOD


def buy(db: Session, ctx, *, number: str, label: str | None = None) -> VoiceCallerId:
    """Buy at Vobiz, record it and charge the first month, all or nothing: if anything after the purchase fails, the
    number is given back (also when the purchase itself timed out, since it may have gone through). Commits."""
    from app.services.billing import wallet as wl
    from app.services.voice import connections

    ctx.require(Perm.VOICE_WRITE)
    _require_open()
    conn = _ready(db, ctx)
    number = "+" + "".join(c for c in (number or "") if c.isdigit())
    item = None if _taken(db, ctx.application_id, number) else \
        next((r for r in _inventory(number[-6:]) if r["e164"] == number), None)
    if item is None:
        raise ValidationFailed("That number was just taken. Pick another one.", code="NUMBER_TAKEN")
    price = price_for(item.get("monthly_fee"))
    w = wl.get_wallet(db, ctx.organization_id)
    if wl.available(db, w, ctx.application_id) < wl.convert(price, CURRENCY, w.currency):
        raise ValidationFailed(f"Add money to your wallet first: the number costs ₹{price} a month.",
                               code="INSUFFICIENT_BALANCE")
    live = not _simulated()
    sub_id = conn.account_ref
    try:
        if live:
            _partner().purchase(number)
            _partner().assign(number, sub_id)
        n = connections._add(db, ctx, conn, number, ref=number, label=label, kind="exophone")
        if n is None:
            raise ValidationFailed("Only Indian numbers can be bought", code="UNSUPPORTED_COUNTRY")
        now = utcnow()
        n.monthly_price, n.currency, n.paid_until, n.renewal_failed_at = price, CURRENCY, now + PERIOD, None
        n.status, n.outbound = "active", True
        if not _charge(db, n, now):
            raise ValidationFailed(f"Add money to your wallet first: the number costs ₹{price} a month.",
                                   code="INSUFFICIENT_BALANCE")
        audit_service.record(db, "voice.number_bought", actor_user_id=ctx.user.id,
                             organization_id=ctx.organization_id, application_id=ctx.application_id,
                             target_type="voice_caller_id", target_id=n.id,
                             summary=f"Bought {n.number} for ₹{price} a month")
        nid = n.id
        db.commit()
    except Exception as exc:
        db.rollback()
        if live:
            _release_at_vobiz(number)
        if isinstance(exc, ValidationFailed):
            raise
        if isinstance(exc, _provider_errors()):
            raise ValidationFailed("The number couldn't be bought just now. Nothing was charged; try again or pick "
                                   "another number.", code="PURCHASE_FAILED") from exc
        raise
    return db.get(VoiceCallerId, nid)


def _release_at_vobiz(number: str) -> bool:
    """True when Vobiz no longer bills Lead Orbit for the number (or nothing real was bought)."""
    if _simulated():
        return True
    try:
        _partner().release(number)
    except _provider_errors() as exc:
        log.error("vobiz_release_failed", number=number, error=str(exc)[:200])
        return False
    return True


def release(db: Session, n: VoiceCallerId, *, actor_id: str | None = None, reason: str = "released") -> None:
    """Give a bought number back: calls from and to it stop, and its rent ends (no refund for the current month).
    If Vobiz can't be reached the row stays as "releasing" (not callable, not charged) and renew_due tries again."""
    conn = db.get(VoiceConnection, n.connection_id) if n.connection_id else None
    gone = True if conn is not None and _is_sim(conn) else _release_at_vobiz(n.number)
    for r in db.scalars(select(VoiceReceptionist).where(VoiceReceptionist.caller_id_id == n.id)):
        r.status, r.caller_id_id = "lapsed", None
    if not gone:
        if n.status != "releasing":
            n.status, n.outbound = "releasing", False
            audit_service.record(db, "voice.number_release_pending", actor_user_id=actor_id,
                                 organization_id=n.organization_id, application_id=n.application_id,
                                 target_type="voice_caller_id", target_id=n.id,
                                 summary=f"Releasing {n.number} ({reason}); our partner will be asked again")
        db.flush()
        return
    audit_service.record(db, "voice.number_released", actor_user_id=actor_id, organization_id=n.organization_id,
                         application_id=n.application_id, target_type="voice_caller_id", target_id=n.id,
                         summary=f"Released {n.number} ({reason})")
    db.delete(n)
    db.flush()


def release_all(db: Session, application_id: str, *, actor_id: str | None = None, reason: str) -> None:
    """A workspace is deleted: give back its bought numbers and close its Vobiz sub-account (with the KYC record
    Vobiz holds). A number Vobiz doesn't take yet stays "releasing" and is retried hourly."""
    conn = managed(db, application_id)
    if conn is None:
        return
    for n in list(db.scalars(select(VoiceCallerId).where(VoiceCallerId.connection_id == conn.id))):
        release(db, n, actor_id=actor_id, reason=reason)
    left = db.scalar(select(VoiceCallerId.id).where(VoiceCallerId.connection_id == conn.id).limit(1))
    if left is None and not _is_sim(conn) and not _simulated():
        try:
            _partner().delete_sub_account(conn.account_ref)
        except _provider_errors() as exc:
            log.error("vobiz_sub_account_not_closed", connection_id=conn.id, error=str(exc)[:200])
            return
    if left is None:
        db.delete(conn)
        db.flush()


def get_number(db: Session, ctx, number_id: str) -> VoiceCallerId:
    n = db.get(VoiceCallerId, number_id) if number_id else None
    if n is None or n.application_id != ctx.application_id or n.monthly_price is None:
        raise NotFound("Number not found")
    return n


def pay_now(db: Session, ctx, number_id: str) -> VoiceCallerId:
    """After a top-up: pay an unpaid number's rent now instead of waiting for the hourly run."""
    ctx.require(Perm.VOICE_WRITE)
    n = get_number(db, ctx, number_id)
    if n.renewal_failed_at is None or n.status == "releasing":
        return n
    start = n.paid_until or utcnow()
    if not _charge(db, n, start):
        raise ValidationFailed(f"Add money to your wallet first: the number costs ₹{n.monthly_price} a month.",
                               code="INSUFFICIENT_BALANCE")
    n.paid_until, n.renewal_failed_at, n.status = _next_period(start, utcnow()), None, "active"
    return n


# ------------------------------------------------------------------ monthly rent


def _renew_one(db: Session, n: VoiceCallerId, now: datetime) -> None:
    from app.models import Application
    from app.services.forms.service import members_with
    from app.services.notification_service import notify

    conn = db.get(VoiceConnection, n.connection_id) if n.connection_id else None
    app = db.get(Application, n.application_id) if n.application_id else None
    if n.status == "releasing":
        release(db, n, reason="retry")
    elif app is None or app.deleted_at is not None:
        release(db, n, reason="workspace deleted")
    elif conn is None or (_is_sim(conn) and not _simulated()):
        release(db, n, reason="a test-mode number")  # never charge for a made-up number once calls are live
    elif _charge(db, n, n.paid_until or now):
        n.paid_until, n.renewal_failed_at, n.status = _next_period(n.paid_until, now), None, "active"
    elif n.renewal_failed_at is None:
        n.renewal_failed_at, n.status = now, "unpaid"
        for uid in members_with(db, n.organization_id, n.application_id, Perm.VOICE_WRITE):
            notify(db, uid, type_="voice_number_unpaid", title=f"Phone number {n.number} paused",
                   body=f"Its monthly fee couldn't be paid from your wallet. Top up within "
                        f"{settings.VOICE_NUMBER_GRACE_DAYS} days to keep this number.",
                   link=f"/apps/{n.application_id}/voice/numbers", level="warning",
                   organization_id=n.organization_id, application_id=n.application_id)
    elif n.renewal_failed_at <= now - timedelta(days=settings.VOICE_NUMBER_GRACE_DAYS):
        release(db, n, reason="monthly fee unpaid")


def renew_due(db: Session, now: datetime | None = None) -> int:
    """Hourly: charge bought numbers whose 30 days are up; pause unpaid ones, release them after the grace period;
    retry releases Vobiz didn't take. One failing number never stops the others."""
    from sqlalchemy import or_

    now = now or utcnow()
    done = 0
    ids = list(db.scalars(select(VoiceCallerId.id).where(
        VoiceCallerId.monthly_price.is_not(None),
        or_(VoiceCallerId.paid_until <= now, VoiceCallerId.status == "releasing"))))
    for nid in ids:
        try:
            n = db.get(VoiceCallerId, nid)
            if n is not None:
                _renew_one(db, n, now)
                done += 1
            db.commit()
        except Exception:  # noqa: BLE001 - e.g. no exchange rate for the wallet's currency
            db.rollback()
            log.exception("voice_number_renewal_failed", number_id=nid)
    return done
