"""Organization wallets.

* The ledger is append-only. Every entry locks the wallet row, checks an idempotency key and
  updates the cached balance in the same transaction, so retries never double-charge.
* Launching a campaign places a hold for its estimated cost; it fails if the available balance
  (balance minus open holds) cannot cover it. Holds are released when the campaign ends.
* Usage is charged from the channel records themselves (accepted emails, SMS cost, call minutes) by
  settle_usage(), which charges only the difference since the last settlement. The plan's usage
  multiplier (Pro: 20% off) is applied to each campaign's cumulative total, so the difference stays correct.
* Ledger types: trial_credit | test_credit | referral_credit | credit | usage | adjustment | refund | subscription
  (plan fees) | recurring (monthly fees such as phone-number rental; see subscriptions.py).
* Amounts in another currency are converted with the platform's configured rate, recorded on the entry.
"""
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ValidationFailed
from app.core.logging import get_logger
from app.models import Organization
from app.models.billing import UsageSettlement, Wallet, WalletHold, WalletTransaction
from app.utils.time import utcnow

log = get_logger(__name__)
Q = Decimal("0.0001")


def dec(x) -> Decimal:
    return Decimal(str(x or 0)).quantize(Q, rounding=ROUND_HALF_UP)


WALLET_CURRENCY = {"IN": "INR", "AE": "AED"}


def currency_for(country: str | None) -> str:
    """Wallet currency for an organization's country: INR (India), AED (UAE), USD everywhere else."""
    return WALLET_CURRENCY.get((country or "").upper(), "USD")


def _rate(from_cur: str, to_cur: str) -> Decimal | None:
    """Direct rate from settings.FX_RATES, or the inverse of the opposite pair."""
    rate = settings.FX_RATES.get(f"{from_cur}_{to_cur}")
    if rate:
        return Decimal(str(rate))
    inverse = settings.FX_RATES.get(f"{to_cur}_{from_cur}")
    if inverse:
        return Decimal("1") / Decimal(str(inverse))
    return None


def convert(amount, from_cur: str | None, to_cur: str) -> Decimal:
    """Platform conversion rate (settings.FX_RATES), e.g. {"USD_INR": 83.0, "USD_AED": 3.6725}.

    Without a direct pair (e.g. INR to AED) the amount is converted through USD."""
    a = dec(amount)
    if not from_cur or from_cur == to_cur:
        return a
    rate = _rate(from_cur, to_cur)
    if rate is None and "USD" not in (from_cur, to_cur):
        first, second = _rate(from_cur, "USD"), _rate("USD", to_cur)
        if first is not None and second is not None:
            rate = first * second
    if rate is None:
        raise ValidationFailed(f"No conversion rate from {from_cur} to {to_cur}", code="NO_FX_RATE")
    return dec(a * rate)


def get_wallet(db: Session, organization_id: str, lock: bool = False) -> Wallet:
    q = select(Wallet).where(Wallet.organization_id == organization_id)
    if lock:
        q = q.with_for_update()
    w = db.scalar(q)
    if w is not None:
        return w
    org = db.get(Organization, organization_id)
    cur = currency_for(org.country if org else None)
    w = Wallet(organization_id=organization_id, currency=cur, balance=0,
               low_balance_threshold=settings.LOW_BALANCE_DEFAULT.get(cur, 0))
    sp = db.begin_nested()
    try:
        db.add(w)
        sp.commit()
    except IntegrityError:
        sp.rollback()
        return db.scalar(q)
    trial = settings.TRIAL_CREDIT.get(cur) if not settings.payments_live else None
    if trial:
        post(db, w, "trial_credit", trial, description="Trial credit for simulation mode (not real money)",
             idempotency_key="trial")
    return w


def follow_country(db: Session, organization_id: str, country: str | None) -> str | None:
    """The organization's country changed: move its wallet to that country's currency.

    Only while no real money has moved (the wallet holds nothing but the free trial / welcome credit, with no
    payments, usage or holds): the free credit is then re-issued in the new currency. Otherwise the change is refused,
    because past payments, invoices and refunds are in the old currency. Returns the new currency, or None when the
    wallet doesn't exist yet (it will be created in the right currency) or already matches."""
    from app.models.payment import Payment

    new = currency_for(country)
    w = db.scalar(select(Wallet).where(Wallet.organization_id == organization_id).with_for_update())
    if w is None or w.currency == new:
        return None
    txs = list(db.scalars(select(WalletTransaction).where(WalletTransaction.wallet_id == w.id)
                          .order_by(WalletTransaction.created_at, WalletTransaction.id)))
    moved = (any(t.type != "trial_credit" for t in txs)
             or db.scalar(select(Payment.id).where(Payment.organization_id == organization_id,
                                                   Payment.status.in_(("pending", "paid"))).limit(1))
             or db.scalar(select(WalletHold.id).where(WalletHold.wallet_id == w.id).limit(1)))
    if moved:
        raise ValidationFailed(f"Your wallet already has payments or usage in {w.currency}, so its currency can't "
                               "change with the country. Contact support to move it.", code="WALLET_CURRENCY_LOCKED",
                               details={"field": "country"})
    old, balance = w.currency, Decimal("0")
    for t in txs:
        if (t.meta or {}).get("welcome"):
            amt = welcome_amount(new) or Decimal("0")
        else:
            amt = dec(settings.TRIAL_CREDIT.get(new, 0))
        balance += amt
        t.amount, t.balance_after = amt, balance
    w.currency, w.balance = new, balance
    w.low_balance_threshold = settings.LOW_BALANCE_DEFAULT.get(new, 0)
    w.low_balance_notified_at = None
    log.info("wallet_currency_changed", organization_id=organization_id, old=old, new=new)
    return new


WELCOME_REF = "welcome_credit"  # reference_type of the entry; reference_id is the owner's user id


def welcome_amount(currency: str) -> Decimal | None:
    """settings.TRIAL_CREDIT_INR in the wallet's currency (2 decimals), or None when off or not convertible."""
    inr = dec(settings.TRIAL_CREDIT_INR)
    if inr <= 0:
        return None
    try:
        amt = convert(inr, "INR", currency)
    except ValidationFailed:
        log.warning("welcome_credit_no_fx_rate", currency=currency)
        return None
    amt = amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return amt if amt > 0 else None


def grant_welcome_credit(db: Session, user) -> WalletTransaction | None:
    """Live payments only: a one-time, non-refundable welcome credit for the first organization `user` owns.

    Abuse limits: the owner's email must be verified, each user can earn it once (ever, across organizations,
    even deleted ones), and each organization receives it once. Called when an organization is created and when
    an email address is verified, so the order of the two does not matter. Returns the entry, or None."""
    from app.models import OrganizationMember, User

    if not settings.payments_live or user is None or user.email_verified_at is None:
        return None
    if dec(settings.TRIAL_CREDIT_INR) <= 0:
        return None
    # Serialise grants for this user (two organizations created at once must not both get credit).
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    if db.scalar(select(WalletTransaction.id).where(WalletTransaction.reference_type == WELCOME_REF,
                                                    WalletTransaction.reference_id == user.id).limit(1)):
        return None
    org = db.scalar(select(Organization).join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
                    .where(OrganizationMember.user_id == user.id, OrganizationMember.role_key == "owner",
                           Organization.deleted_at.is_(None))
                    .order_by(OrganizationMember.created_at, Organization.created_at, Organization.id).limit(1))
    if org is None:
        return None
    w = get_wallet(db, org.id)
    amount = welcome_amount(w.currency)
    if amount is None:
        return None
    tx = post(db, w, "trial_credit", amount, description="Welcome credit (non-refundable)", idempotency_key="welcome",
              reference_type=WELCOME_REF, reference_id=user.id,
              meta={"refundable": False, "welcome": True, "inr_amount": float(dec(settings.TRIAL_CREDIT_INR))})
    if tx is not None:
        log.info("welcome_credit_granted", organization_id=org.id, user_id=user.id, amount=float(amount),
                 currency=w.currency)
    return tx


def try_welcome_credit(db: Session, user) -> None:
    """grant_welcome_credit() for sign-up and organization flows: a problem is logged, never raised."""
    if not settings.payments_live:
        return
    try:
        with db.begin_nested():
            grant_welcome_credit(db, user)
    except Exception:  # noqa: BLE001 - a credit problem must never block verifying an email or creating an org
        log.exception("welcome_credit_failed", user_id=getattr(user, "id", None))


def welcome_credit(db: Session, w: Wallet) -> dict | None:
    """The wallet's welcome credit entry, for the billing page."""
    tx = db.scalar(select(WalletTransaction).where(WalletTransaction.wallet_id == w.id,
                                                   WalletTransaction.reference_type == WELCOME_REF).limit(1))
    if tx is None:
        return None
    return {"amount": float(tx.amount), "currency": w.currency, "granted_at": tx.created_at.isoformat()}


def held(db: Session, w: Wallet) -> Decimal:
    return dec(db.scalar(select(func.coalesce(func.sum(WalletHold.amount), 0)).where(
        WalletHold.wallet_id == w.id, WalletHold.status == "open")))


def available(db: Session, w: Wallet, application_id: str | None = None) -> Decimal:
    """Balance less holds for running campaigns. For a workspace with a "stop" budget (services/agency/budgets.py),
    no more than what is left of its budget this month."""
    avail = dec(w.balance) - held(db, w)
    if application_id:
        from app.services.agency import budgets

        left = budgets.cap(db, w.organization_id, application_id)
        if left is not None:
            avail = min(avail, left)
    return avail


def post(db: Session, w: Wallet, type_: str, amount, *, description: str, idempotency_key: str,
         application_id: str | None = None, channel: str | None = None, reference_type: str | None = None,
         reference_id: str | None = None, meta: dict | None = None, actor_id: str | None = None
         ) -> WalletTransaction | None:
    """Append one ledger entry. Returns None if this idempotency key was already recorded."""
    if db.scalar(select(WalletTransaction.id).where(WalletTransaction.wallet_id == w.id,
                                                    WalletTransaction.idempotency_key == idempotency_key)):
        return None
    db.flush()  # earlier entries in this transaction must be written before the locked re-read
    db.refresh(w, with_for_update=True)
    amt = dec(amount)
    new_balance = dec(w.balance) + amt
    tx = WalletTransaction(wallet_id=w.id, organization_id=w.organization_id, application_id=application_id,
                           type=type_, channel=channel, amount=amt, balance_after=new_balance,
                           reference_type=reference_type, reference_id=reference_id, description=description[:255],
                           meta=meta or {}, idempotency_key=idempotency_key[:160], created_by_id=actor_id)
    sp = db.begin_nested()
    try:
        db.add(tx)
        sp.commit()
    except IntegrityError:
        sp.rollback()
        return None
    w.balance = new_balance
    threshold = dec(w.low_balance_threshold)
    # Alerts look at the available credit (balance minus holds for running campaigns): that is what new work can use.
    if amt < 0:
        avail = available(db, w)
        if avail <= 0:
            _empty(db, w, avail)
        elif avail < threshold:
            _low_balance(db, w, avail)
    elif amt > 0 and new_balance >= threshold:
        w.low_balance_notified_at = w.empty_notified_at = w.runway_notified_at = None
    if application_id and amt < 0 and type_ in ("usage", "recurring"):
        from app.services.agency import budgets

        budgets.after_charge(db, w.organization_id, application_id, w.currency)
    return tx


def _admins(db: Session, w: Wallet):
    from app.models import OrganizationMember

    return list(db.scalars(select(OrganizationMember.user_id).where(
        OrganizationMember.organization_id == w.organization_id, OrganizationMember.role_key.in_(("owner", "admin")))))


def _autopay_note(db: Session, w: Wallet) -> str | None:
    """With UPI AutoPay auto-recharge on, the alert says a top-up is on its way, so nobody pays twice."""
    from app.models import PaymentMandate

    m = db.scalar(select(PaymentMandate).where(PaymentMandate.organization_id == w.organization_id,
                                               PaymentMandate.status == "active",
                                               PaymentMandate.auto_recharge.is_(True)).limit(1))
    if m is None or not m.recharge_amount:
        return None
    return (f"UPI AutoPay will add {w.currency} {dec(m.recharge_amount):,.2f}; your bank notifies you a day before "
            "the debit, so there is no need to top up by hand.")


def _alert(db: Session, w: Wallet, type_: str, level: str, title: str, body: str) -> None:
    from app.services.notification_service import notify

    for uid in _admins(db, w):
        notify(db, uid, type_=type_, level=level, title=title, body=body,
               link=f"/orgs/{w.organization_id}/billing", organization_id=w.organization_id)


def _low_balance(db: Session, w: Wallet, avail: Decimal | None = None) -> None:
    if w.low_balance_notified_at and w.low_balance_notified_at > utcnow() - timedelta(days=1):
        return
    avail = available(db, w) if avail is None else avail
    w.low_balance_notified_at = utcnow()
    note = _autopay_note(db, w)
    _alert(db, w, "low_balance", "warning", "Wallet balance is low",
           f"{w.currency} {avail:,.2f} available. " + (note or "Add credit to keep campaigns sending."))


def _empty(db: Session, w: Wallet, avail: Decimal) -> None:
    """Out of credit: new campaigns, AI calls and AI replies stop until credit is added. At most once a day."""
    now = utcnow()
    w.low_balance_notified_at = w.low_balance_notified_at or now  # the low-balance alert (and AI Team trigger) count too
    if w.empty_notified_at and w.empty_notified_at > now - timedelta(days=1):
        return
    w.empty_notified_at = now
    note = _autopay_note(db, w)
    _alert(db, w, "wallet_empty", "error", "Wallet is out of credit",
           f"{w.currency} {avail:,.2f} available. Campaigns, AI calls and AI replies are paused until credit is "
           "added. " + (note or "Add credit to restart them."))


RUNWAY_DAYS = 3  # warn when the credit lasts fewer days than this at the last 7 days' pace


def run_runway_alerts(db: Session, now=None) -> int:
    """Daily early warning: the credit is still above the alert level but runs out within RUNWAY_DAYS at the
    last 7 days' pace. At most once every RUNWAY_DAYS days per wallet."""
    now = now or utcnow()
    since = now - timedelta(days=7)
    spend = db.execute(select(WalletTransaction.wallet_id, func.sum(WalletTransaction.amount)).where(
        WalletTransaction.type == "usage", WalletTransaction.created_at >= since)
        .group_by(WalletTransaction.wallet_id).having(func.sum(WalletTransaction.amount) < 0)).all()
    sent = 0
    for wallet_id, total in spend:
        w = db.get(Wallet, wallet_id)
        if w is None or (w.runway_notified_at and w.runway_notified_at > now - timedelta(days=RUNWAY_DAYS)):
            continue
        daily = -dec(total) / 7
        avail = available(db, w)
        if avail <= 0 or avail < dec(w.low_balance_threshold) or daily <= 0:
            continue  # the low-balance / empty alerts cover these
        days = avail / daily
        if days >= RUNWAY_DAYS:
            continue
        w.runway_notified_at = now
        left = "less than a day" if days < 1 else f"about {int(days)} day{'s' if int(days) != 1 else ''}"
        note = _autopay_note(db, w)
        _alert(db, w, "wallet_runway", "warning", "Credit runs out soon",
               f"At your last 7 days' pace ({w.currency} {daily:,.2f} a day), {w.currency} {avail:,.2f} lasts {left}. "
               + (note or "Add credit so campaigns keep sending."))
        sent += 1
    db.commit()
    return sent


# ------------------------------------------------------------------ holds


def place_hold(db: Session, organization_id: str, application_id: str, reference_type: str, reference_id: str,
               amount, currency: str | None, description: str) -> WalletHold:
    w = get_wallet(db, organization_id, lock=True)
    existing = db.scalar(select(WalletHold).where(WalletHold.reference_type == reference_type,
                                                  WalletHold.reference_id == reference_id))
    if existing is not None:
        return existing
    need = dec(convert(amount, currency, w.currency) * _multiplier(db, organization_id, reference_type.split("_")[0]))
    from app.services.agency import budgets

    budgets.require(db, organization_id, application_id, need)
    if available(db, w) < need:
        raise ValidationFailed(
            f"Not enough credit: this needs about {w.currency} {need:,.2f} and {w.currency} "
            f"{available(db, w):,.2f} is available. Add credit to continue.", code="INSUFFICIENT_BALANCE")
    h = WalletHold(wallet_id=w.id, application_id=application_id, reference_type=reference_type,
                   reference_id=reference_id, amount=need, description=description[:255], status="open")
    db.add(h)
    db.flush()
    return h


def release_hold(db: Session, reference_type: str, reference_id: str) -> None:
    h = db.scalar(select(WalletHold).where(WalletHold.reference_type == reference_type,
                                           WalletHold.reference_id == reference_id, WalletHold.status == "open"))
    if h is not None:
        h.status, h.released_at = "released", utcnow()


def can_spend(db: Session, organization_id: str, application_id: str | None = None) -> bool:
    w = get_wallet(db, organization_id)
    return available(db, w, application_id) > 0


def coverage(db: Session, organization_id: str, amount, currency: str | None, channel: str | None = None,
             application_id: str | None = None) -> dict:
    """For readiness checks: does the available balance (and the workspace's budget) cover an estimate?"""
    w = get_wallet(db, organization_id)
    need = dec(convert(amount, currency, w.currency) * _multiplier(db, organization_id, channel))
    avail = available(db, w, application_id)
    return {"ok": avail >= need, "need": float(need), "available": float(avail), "currency": w.currency}


# ------------------------------------------------------------------ usage


def email_price(country: str | None) -> tuple[Decimal, str]:
    t = settings.EMAIL_PRICING.get(country or "", settings.EMAIL_PRICING["default"])
    return dec(t["per_email"]), t["currency"]


def _usage_rows(db: Session):
    """(channel, campaign, total cost in campaign currency, currency, final?) for campaigns with usage."""
    from app.models import Application
    from app.models.email import EmailCampaign, EmailMessage
    from app.models.sms import SmsCampaign, SmsMessage
    from app.models.voice import VoiceCall, VoiceCampaign
    from app.models.whatsapp import WaCampaign, WaMessage

    final_states = ("completed", "cancelled", "failed")
    open_settled = select(UsageSettlement.campaign_id).where(UsageSettlement.final.is_(True))
    # Email: accepted messages × the price for the application's market.
    for c, sent, country in db.execute(
            select(EmailCampaign, func.count(EmailMessage.id), Application.default_country)
            .join(EmailMessage, EmailMessage.campaign_id == EmailCampaign.id)
            .join(Application, Application.id == EmailCampaign.application_id)
            .where(EmailMessage.accepted_at.is_not(None), EmailCampaign.id.not_in(open_settled))
            .group_by(EmailCampaign.id, Application.default_country)):
        price, cur = email_price(country)
        yield "email", c, dec(price * sent), cur, c.status in final_states, sent
    for model, msg, cost_col, channel in ((SmsCampaign, SmsMessage, SmsMessage.cost, "sms"),
                                          (VoiceCampaign, VoiceCall, VoiceCall.cost, "voice"),
                                          (WaCampaign, WaMessage, WaMessage.fee, "whatsapp")):
        for c, total, n in db.execute(
                select(model, func.coalesce(func.sum(cost_col), 0),
                       func.sum(case((cost_col > 0, 1), else_=0)))
                .join(msg, msg.campaign_id == model.id)
                .where(model.id.not_in(open_settled), model.launched_at.is_not(None))
                .group_by(model.id)):
            yield channel, c, dec(total), c.currency, c.status in final_states, int(n or 0)


def _multiplier(db: Session, organization_id: str, channel: str | None = None) -> Decimal:
    """The plan's usage discount. Channels priced at provider cost + a thin markup (calls: Telnyx + 10%)
    are never discounted, or every discounted minute would be sold below cost."""
    if channel in settings.NO_DISCOUNT_CHANNELS:
        return Decimal("1")
    from app.services.billing.plans import usage_multiplier

    return usage_multiplier(db, organization_id)


def settle_usage(db: Session) -> int:
    """Charge each campaign's usage not yet charged. Safe to run any number of times.

    The amount due is the campaign's cumulative cost × the organization's plan multiplier, and only
    the part above what was already charged is debited."""
    entries = 0
    multipliers: dict[tuple[str, str], Decimal] = {}
    for channel, c, total, cur, final, units in list(_usage_rows(db)):
        w = get_wallet(db, c.organization_id)
        s = db.scalar(select(UsageSettlement).where(UsageSettlement.channel == channel,
                                                    UsageSettlement.campaign_id == c.id))
        if s is None:
            s = UsageSettlement(wallet_id=w.id, channel=channel, campaign_id=c.id, charged=0, final=False)
            db.add(s)
            db.flush()
        key = (c.organization_id, channel)
        if key not in multipliers:
            multipliers[key] = _multiplier(db, c.organization_id, channel)
        mult = multipliers[key]
        due = dec(convert(total, cur or w.currency, w.currency) * mult)
        delta = due - dec(s.charged)
        if delta > 0:
            label = {"email": "Email", "sms": "SMS", "voice": "Voice", "whatsapp": "WhatsApp"}[channel]
            tx = post(db, w, "usage", -delta, description=f"{label} usage: {c.name}"[:255],
                      idempotency_key=f"usage:{channel}:{c.id}:{due}", application_id=c.application_id,
                      channel=channel, reference_type=f"{channel}_campaign", reference_id=c.id,
                      meta={"units": units, "original_amount": float(total), "original_currency": cur,
                            **({"plan_discount": float(1 - mult)} if mult != 1 else {})})
            if tx is not None:
                entries += 1
            s.charged = due
        if final:
            s.final = True
            release_hold(db, f"{channel}_campaign", c.id)
    db.flush()
    return entries


def release_finished_holds(db: Session) -> int:
    """Release holds for campaigns that ended, including those that never sent anything."""
    from app.models.email import EmailCampaign
    from app.models.sms import SmsCampaign
    from app.models.voice import VoiceCampaign
    from app.models.whatsapp import WaCampaign

    models = {"email_campaign": EmailCampaign, "sms_campaign": SmsCampaign, "voice_campaign": VoiceCampaign,
              "whatsapp_campaign": WaCampaign}
    n = 0
    for h in list(db.scalars(select(WalletHold).where(WalletHold.status == "open"))):
        c = db.get(models.get(h.reference_type, EmailCampaign), h.reference_id)
        if c is None or c.status in ("completed", "cancelled", "failed", "draft"):
            h.status, h.released_at = "released", utcnow()
            n += 1
    return n


def run_settlement() -> dict:
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        entries = settle_usage(db)
        released = release_finished_holds(db)
        db.commit()
    return {"entries": entries, "released": released}


def wallet_check(db: Session, organization_id: str, amount, currency: str | None, application_id: str | None = None):
    """Readiness item: does the available credit (within the workspace's "stop" budget) cover this estimate?"""
    from app.schemas.email import ReadinessCheck

    cov = coverage(db, organization_id, amount, currency, application_id=application_id)
    detail = None if cov["ok"] else (f"Needs about {cov['currency']} {cov['need']:,.2f}; {cov['currency']} "
                                     f"{cov['available']:,.2f} is available"
                                     + (" within this workspace's monthly budget. An owner or admin can raise it on "
                                        "the Clients page." if coverage(db, organization_id, amount, currency)["ok"]
                                        else ". Add credit in Billing."))
    return ReadinessCheck(key="wallet", label="Enough credit", ok=cov["ok"], detail=detail)


def hold_or_fail(db: Session, c, channel: str, amount, currency: str | None) -> str | None:
    """Place a launch hold; return an error message instead of raising."""
    try:
        place_hold(db, c.organization_id, c.application_id, f"{channel}_campaign", c.id, amount, currency,
                   f"{ {'email': 'Email', 'sms': 'SMS', 'voice': 'Voice', 'whatsapp': 'WhatsApp'}[channel]} "
                   f"campaign: {c.name}")
        return None
    except ValidationFailed as exc:
        return exc.message
