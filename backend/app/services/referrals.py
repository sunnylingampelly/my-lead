"""Referrals: "Refer a business, both of you get credit".

* Every organization has a referral link (`/?ref=CODE` on the website). The browser keeps the code for
  REFERRAL_SIGNUP_DAYS and sends it when the person creates their first organization; attach() then records a
  pending referral, unless it is a self-referral (the person already belongs to the referring organization), the
  person already owns another organization, or their account is older than the signup window.
* The referral qualifies when the new business pays for a top-up of at least REFERRAL_MIN_TOPUP_INR (converted to
  its currency) within REFERRAL_QUALIFY_DAYS (payments.mark_paid calls on_payment()). Both rewards are then due
  REFERRAL_HOLD_DAYS later: reward_due() (daily) voids the referral if that payment was refunded meanwhile, and
  otherwise credits both wallets with non-refundable "referral_credit" (refunds.NON_REFUNDABLE_TYPES). A referrer
  gets at most REFERRAL_MAX_PER_MONTH rewards a calendar month; the rest wait for the next month.
* Before any credit, referral_checks compares the two businesses (people, tax ID, billing details, how they paid,
  where they signed in from). A strong match (same PAN, email, UPI ID or payer phone) ends the referral; a weak one
  (same network, company domain, website, card or address) holds it in "review" until a super admin approves or
  rejects it (decide()).
* Lead Orbit never pays out money: rewards are wallet credit only, used for its own services.
"""
import secrets
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Organization, OrganizationMember, User
from app.models.payment import Payment, PaymentRefund
from app.models.referral import Referral
from app.services import audit_service, referral_checks
from app.services.billing import wallet as wl
from app.utils.time import utcnow

log = get_logger(__name__)

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
CODE_LEN = 8
CREDIT_TYPE = "referral_credit"
LINKED_REASON = "Linked to the referring business"


def enabled() -> bool:
    return bool(settings.REFERRALS_ENABLED)


def _amount(inr, currency: str) -> Decimal | None:
    """An INR setting in `currency` (2 decimals), or None when 0 or not convertible."""
    value = Decimal(str(inr or 0))
    if value <= 0:
        return None
    try:
        out = wl.convert(value, "INR", currency).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except ValidationFailed:
        return None
    return out if out > 0 else None


def _clean(code: str | None) -> str:
    return "".join(ch for ch in (code or "").upper() if ch.isalnum())[:16]


def code_for(db: Session, org: Organization) -> str:
    """The organization's referral code, made the first time it is needed."""
    if org.referral_code:
        return org.referral_code
    for _ in range(10):
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
        if not db.scalar(select(Organization.id).where(Organization.referral_code == code)):
            org.referral_code = code
            db.flush()
            return code
    raise RuntimeError("could not make a unique referral code")


def lookup(db: Session, code: str | None) -> Organization | None:
    """The active organization a code belongs to, or None."""
    c = _clean(code)
    if len(c) < 4:
        return None
    org = db.scalar(select(Organization).where(Organization.referral_code == c, Organization.deleted_at.is_(None)))
    if org is None or org.status != "active" or org.is_platform:
        return None
    return org


def link(code: str) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/?ref={code}"


def public_info(db: Session, code: str) -> dict:
    """For the sign-up page: whether the code is good, who invited, and what the new business gets (in INR)."""
    org = lookup(db, code) if enabled() else None
    if org is None:
        return {"valid": False}
    return {"valid": True, "referrer": org.name, "friend_reward_inr": float(settings.REFERRAL_FRIEND_REWARD_INR),
            "min_topup_inr": float(settings.REFERRAL_MIN_TOPUP_INR)}


# ------------------------------------------------------------------ signing up through a link


def attach(db: Session, user: User, org: Organization, code: str | None) -> Referral | None:
    """Called when `user` creates `org` with a referral code from their browser. Never raises."""
    if not code or not enabled():
        return None
    try:
        with db.begin_nested():
            return _attach(db, user, org, code)
    except Exception:  # noqa: BLE001 - a referral problem must never block creating an organization
        log.exception("referral_attach_failed", organization_id=org.id)
        return None


def _skip(reason: str, **kw) -> None:
    log.info("referral_not_attached", reason=reason, **kw)


def _attach(db: Session, user: User, org: Organization, code: str) -> Referral | None:
    referrer = lookup(db, code)
    if referrer is None:
        return _skip("unknown_code", code=_clean(code))
    if referrer.id == org.id:
        return _skip("own_code")
    if db.scalar(select(OrganizationMember.id).where(OrganizationMember.organization_id == referrer.id,
                                                     OrganizationMember.user_id == user.id)):
        return _skip("self_referral", referrer=referrer.id)
    mine = referral_checks.norm_email(user.email)
    if mine and mine in referral_checks.fingerprint(db, referrer.id).values["email"]:
        return _skip("self_referral_alias", referrer=referrer.id)  # ravi+2@gmail.com referring ravi@gmail.com
    owned = db.scalar(select(func.count(OrganizationMember.id)).where(
        OrganizationMember.user_id == user.id, OrganizationMember.role_key == "owner",
        OrganizationMember.organization_id != org.id)) or 0
    if owned:
        return _skip("not_a_new_business", user_id=user.id)
    if user.created_at and user.created_at < utcnow() - timedelta(days=settings.REFERRAL_SIGNUP_DAYS):
        return _skip("account_too_old", user_id=user.id)
    if db.scalar(select(Referral.id).where(Referral.referred_organization_id == org.id)):
        return None
    r = Referral(referrer_organization_id=referrer.id, referred_organization_id=org.id, referred_user_id=user.id,
                 code=referrer.referral_code, status="pending")
    db.add(r)
    db.flush()
    audit_service.record(db, "referral.joined", actor_user_id=user.id, organization_id=org.id,
                         target_type="referral", target_id=r.id, summary=f"Joined through {referrer.name}'s referral link")
    audit_service.record(db, "referral.signed_up", organization_id=referrer.id, target_type="referral",
                         target_id=r.id, summary="A new business signed up with your referral link")
    return r


# ------------------------------------------------------------------ qualifying and rewarding


def on_payment(db: Session, p: Payment) -> None:
    """After a top-up is paid (payments.mark_paid): a large enough first top-up qualifies a pending referral."""
    if not enabled():
        return
    r = db.scalar(select(Referral).where(Referral.referred_organization_id == p.organization_id,
                                         Referral.status == "pending").with_for_update())
    if r is None:
        return
    now = utcnow()
    if r.created_at < now - timedelta(days=settings.REFERRAL_QUALIFY_DAYS):
        r.status, r.void_reason = "void", f"No top-up within {settings.REFERRAL_QUALIFY_DAYS} days of signing up"
        return
    need = _amount(settings.REFERRAL_MIN_TOPUP_INR, p.currency) or Decimal(0)
    if Decimal(str(p.amount)) < need:
        return  # a smaller top-up doesn't qualify; a later, larger one still can
    r.status, r.qualifying_payment_id = "qualified", p.id
    r.qualified_at, r.reward_at = now, now + timedelta(days=settings.REFERRAL_HOLD_DAYS)
    org = db.get(Organization, r.referred_organization_id)
    _notify(db, r.referrer_organization_id, "referral_qualified", "A business you referred has topped up",
            f"Your referral credit arrives on {r.reward_at:%d %b %Y}.")
    _notify(db, r.referred_organization_id, "referral_qualified", "Your referral credit is on its way",
            f"{org.name if org else 'Your organization'} gets its referral credit on {r.reward_at:%d %b %Y}.")


def _refunded(db: Session, payment_id: str | None) -> bool:
    return bool(payment_id and db.scalar(select(PaymentRefund.id).where(
        PaymentRefund.payment_id == payment_id, PaymentRefund.status.in_(("pending", "success"))).limit(1)))


def _rewarded_this_month(db: Session, referrer_id: str, now: datetime) -> int:
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return db.scalar(select(func.count(Referral.id)).where(Referral.referrer_organization_id == referrer_id,
                                                          Referral.status == "rewarded",
                                                          Referral.rewarded_at >= start)) or 0


def _live(db: Session, org_id: str) -> Organization | None:
    org = db.get(Organization, org_id)
    return org if org is not None and org.deleted_at is None and org.status == "active" else None


def _credit(db: Session, r: Referral, org_id: str, side: str, inr) -> tuple[Decimal | None, str]:
    w = wl.get_wallet(db, org_id)
    amount = _amount(inr, w.currency)
    if amount is not None:
        wl.post(db, w, CREDIT_TYPE, amount, description="Referral credit (non-refundable)",
                idempotency_key=f"referral:{r.id}:{side}", reference_type="referral", reference_id=r.id,
                meta={"refundable": False, "referral": side})
    return amount, w.currency


def reward_due(db: Session, now: datetime | None = None) -> dict:
    """Daily: credit both sides of referrals whose hold has passed (or void them if the top-up was refunded)."""
    now = now or utcnow()
    out = {"rewarded": 0, "voided": 0, "waiting": 0}
    ids = list(db.scalars(select(Referral.id).where(Referral.status == "qualified", Referral.reward_at <= now)
                          .order_by(Referral.reward_at).limit(500)))
    for rid in ids:
        try:
            k = _reward_one(db, rid, now)
            db.commit()
            out[k] = out.get(k, 0) + 1
        except Exception:  # noqa: BLE001 - one bad row must not hold up the others (credits are idempotent)
            db.rollback()
            log.exception("referral_reward_failed", referral_id=rid)
            out["failed"] = out.get("failed", 0) + 1
    return out


def _reward_one(db: Session, rid: str, now: datetime) -> str:
    """Reward, void or keep waiting one qualified referral. Returns which (a key of reward_due's result)."""
    r = db.scalar(select(Referral).where(Referral.id == rid).with_for_update())
    if r is None or r.status != "qualified":
        return "skipped"  # handled meanwhile
    referrer, friend = _live(db, r.referrer_organization_id), _live(db, r.referred_organization_id)
    reason = ("The qualifying top-up didn't go through" if _refunded(db, r.qualifying_payment_id)
              else "The referring organization was closed" if referrer is None
              else "The new organization was closed" if friend is None else None)
    if reason:
        r.status, r.void_reason = "void", reason
        return "voided"
    if (r.checks or {}).get("decision") != "approved":
        signals = referral_checks.linked_signals(db, r.referrer_organization_id, r.referred_organization_id,
                                                 r.referred_user_id)
        r.checks = {"signals": signals, "at": now.isoformat()}
        if any(s["strength"] == referral_checks.STRONG for s in signals):
            r.status, r.void_reason = "void", LINKED_REASON
            audit_service.record(db, "referral.linked", organization_id=r.referrer_organization_id,
                                 target_type="referral", target_id=r.id,
                                 summary="Referral ended: the two businesses look like one",
                                 meta={"kinds": [s["kind"] for s in signals]})
            return "voided"
        if signals:
            r.status = "review"  # a super admin decides (decide())
            log.info("referral_needs_review", referral_id=r.id, kinds=[s["kind"] for s in signals])
            return "review"
    if _rewarded_this_month(db, r.referrer_organization_id, now) >= settings.REFERRAL_MAX_PER_MONTH:
        return "waiting"  # over this month's limit: rewarded next month
    r.referrer_reward, r.referrer_currency = _credit(db, r, referrer.id, "referrer", settings.REFERRAL_REWARD_INR)
    r.friend_reward, r.friend_currency = _credit(db, r, friend.id, "friend", settings.REFERRAL_FRIEND_REWARD_INR)
    r.status, r.rewarded_at = "rewarded", now
    audit_service.record(db, "referral.rewarded", organization_id=referrer.id, target_type="referral",
                         target_id=r.id, summary="Referral credit added", meta={"to": "referrer"})
    audit_service.record(db, "referral.rewarded", organization_id=friend.id, target_type="referral",
                         target_id=r.id, summary="Referral credit added", meta={"to": "referred"})
    if r.referrer_reward:
        _notify(db, referrer.id, "referral_rewarded", "Referral credit added",
                f"{r.referrer_currency} {Decimal(str(r.referrer_reward)):,.2f} was added to your wallet for "
                "a business you referred. Thank you!")
    if r.friend_reward:
        _notify(db, friend.id, "referral_rewarded", "Referral credit added",
                f"{r.friend_currency} {Decimal(str(r.friend_reward)):,.2f} was added to your wallet as a "
                "welcome from the business that referred you.")
    if not (r.referrer_reward and r.friend_reward):
        log.warning("referral_reward_not_convertible", referral_id=r.id)
    return "rewarded"


def reverse_for_refund(db: Session, p: Payment, actor_id: str | None) -> None:
    """A platform admin refunds a top-up that qualified a referral: the referral ends, and credit already given for
    it is taken back from both wallets (a balance may go below zero: the credit was spent on a top-up that was
    returned)."""
    r = db.scalar(select(Referral).where(Referral.qualifying_payment_id == p.id).with_for_update())
    if r is None or r.status == "void":
        return
    if r.status == "rewarded":
        for side, org_id, amount in (("referrer", r.referrer_organization_id, r.referrer_reward),
                                     ("friend", r.referred_organization_id, r.friend_reward)):
            if amount:
                wl.post(db, wl.get_wallet(db, org_id), CREDIT_TYPE, -Decimal(str(amount)),
                        description="Referral credit reversed: the qualifying top-up was refunded",
                        idempotency_key=f"referral:{r.id}:{side}:reversed", reference_type="referral",
                        reference_id=r.id, meta={"referral": side, "payment_id": p.id}, actor_id=actor_id)
    r.status, r.void_reason = "void", "The qualifying top-up didn't go through"
    audit_service.record(db, "referral.reversed", actor_user_id=actor_id, organization_id=r.referrer_organization_id,
                         target_type="referral", target_id=r.id, summary="Referral ended: its top-up was refunded")


def _notify(db: Session, org_id: str, type_: str, title: str, body: str) -> None:
    from app.services.notification_service import notify

    for uid in db.scalars(select(OrganizationMember.user_id).where(
            OrganizationMember.organization_id == org_id, OrganizationMember.role_key.in_(("owner", "admin")))):
        notify(db, uid, type_=type_, title=title, body=body, link=f"/orgs/{org_id}/referrals",
               organization_id=org_id)


# ------------------------------------------------------------------ the Refer & earn page


def _mask(name: str | None) -> str:
    """"Sharma Dental Clinic" -> "Sh••• De••• Cl•••": enough to recognise, not to read out."""
    words = (name or "").split()[:4]
    return " ".join(w[:2] + "•••" for w in words) or "A business"


def _out(r: Referral, names: dict[str, str]) -> dict:
    return {"id": r.id, "business": _mask(names.get(r.referred_organization_id)), "status": r.status,
            "signed_up_at": r.created_at.isoformat(),
            "reward_at": r.reward_at.isoformat() if r.reward_at else None,
            "rewarded_at": r.rewarded_at.isoformat() if r.rewarded_at else None,
            "reward": float(r.referrer_reward) if r.referrer_reward is not None else None,
            "currency": r.referrer_currency, "void_reason": r.void_reason}


def overview(db: Session, ctx) -> dict:
    ctx.require(Perm.BILLING_READ)
    w = wl.get_wallet(db, ctx.organization_id)
    cur = w.currency
    terms = {"reward": float(_amount(settings.REFERRAL_REWARD_INR, cur) or 0),
             "friend_reward": float(_amount(settings.REFERRAL_FRIEND_REWARD_INR, cur) or 0),
             "min_topup": float(_amount(settings.REFERRAL_MIN_TOPUP_INR, cur) or 0), "currency": cur,
             "hold_days": settings.REFERRAL_HOLD_DAYS, "max_per_month": settings.REFERRAL_MAX_PER_MONTH,
             "qualify_days": settings.REFERRAL_QUALIFY_DAYS}
    mine = db.scalar(select(Referral).where(Referral.referred_organization_id == ctx.organization_id))
    invited_by = None
    if mine is not None:
        ref = db.get(Organization, mine.referrer_organization_id)
        invited_by = {"referrer": ref.name if ref else None, "status": mine.status,
                      "reward_at": mine.reward_at.isoformat() if mine.reward_at else None,
                      "reward": float(mine.friend_reward) if mine.friend_reward is not None else None,
                      "currency": mine.friend_currency}
    if not enabled():
        return {"enabled": False, "terms": terms, "invited_by": invited_by}
    code = code_for(db, ctx.organization)
    rows = list(db.scalars(select(Referral).where(Referral.referrer_organization_id == ctx.organization_id)
                           .order_by(Referral.created_at.desc()).limit(200)))
    names = dict(db.execute(select(Organization.id, Organization.name).where(
        Organization.id.in_([r.referred_organization_id for r in rows] or [""]))).all())
    earned = sum((Decimal(str(r.referrer_reward)) for r in rows
                  if r.status == "rewarded" and r.referrer_reward is not None and r.referrer_currency == cur),
                 Decimal(0))
    return {"enabled": True, "code": code, "link": link(code), "terms": terms, "invited_by": invited_by,
            "stats": {"signed_up": len(rows), "qualified": sum(r.status in ("qualified", "review") for r in rows),
                      "rewarded": sum(r.status == "rewarded" for r in rows), "earned": float(earned)},
            "referrals": [_out(r, names) for r in rows]}


# ------------------------------------------------------------------ super admin review


def _admin_out(db: Session, r: Referral) -> dict:
    a, b = db.get(Organization, r.referrer_organization_id), db.get(Organization, r.referred_organization_id)
    p = db.get(Payment, r.qualifying_payment_id) if r.qualifying_payment_id else None
    checks = r.checks or {}
    return {"id": r.id, "status": r.status, "void_reason": r.void_reason,
            "referrer": {"id": r.referrer_organization_id, "name": a.name if a else None},
            "referred": {"id": r.referred_organization_id, "name": b.name if b else None},
            "signed_up_at": r.created_at.isoformat(),
            "qualified_at": r.qualified_at.isoformat() if r.qualified_at else None,
            "rewarded_at": r.rewarded_at.isoformat() if r.rewarded_at else None,
            "payment": {"id": p.id, "amount": float(p.amount), "currency": p.currency} if p else None,
            "rewards": {"referrer": float(r.referrer_reward) if r.referrer_reward is not None else None,
                        "referrer_currency": r.referrer_currency,
                        "friend": float(r.friend_reward) if r.friend_reward is not None else None,
                        "friend_currency": r.friend_currency},
            "signals": checks.get("signals", []), "checked_at": checks.get("at"),
            "decision": checks.get("decision"), "note": checks.get("note"),
            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
            "can_decide": _decidable(r)}


def _decidable(r: Referral) -> bool:
    """Waiting for review, or ended by a strong match (a super admin may still judge it genuine)."""
    return r.status == "review" or (r.status == "void" and r.void_reason == LINKED_REASON)


def admin_list(db: Session, status: str | None, page: int, page_size: int) -> dict:
    q = select(Referral)
    if status == "flagged":
        q = q.where((Referral.status == "review") | (Referral.void_reason == LINKED_REASON))
    elif status:
        q = q.where(Referral.status == status)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(Referral.updated_at.desc()).offset((page - 1) * page_size).limit(page_size))
    counts = dict(db.execute(select(Referral.status, func.count(Referral.id)).group_by(Referral.status)).all())
    return {"items": [_admin_out(db, r) for r in rows], "total": total, "page": page, "page_size": page_size,
            "counts": counts}


def decide(db: Session, admin: User, referral_id: str, decision: str, note: str | None) -> dict:
    """approve: the businesses are separate; the credit is given now (or next month over the cap). reject: it ends."""
    r = db.scalar(select(Referral).where(Referral.id == referral_id).with_for_update())
    if r is None:
        raise NotFound("Referral not found")
    if not _decidable(r):
        raise ValidationFailed("Only referrals waiting for review, or ended as linked, can be decided",
                               code="REFERRAL_NOT_IN_REVIEW")
    note = " ".join((note or "").split())[:300] or None
    now = utcnow()
    r.checks = {**(r.checks or {}), "decision": "approved" if decision == "approve" else "rejected", "note": note}
    r.reviewed_by_id, r.reviewed_at = admin.id, now
    if decision == "approve":
        r.status, r.void_reason = "qualified", None
        r.reward_at = min(r.reward_at or now, now)
    else:
        r.status, r.void_reason = "void", LINKED_REASON
    audit_service.record(db, f"admin.referral_{'approved' if decision == 'approve' else 'rejected'}",
                         actor_user_id=admin.id, organization_id=r.referrer_organization_id, target_type="referral",
                         target_id=r.id, summary=f"Referral {'approved' if decision == 'approve' else 'rejected'}"
                         f"{f': {note}' if note else ''}"[:255])
    db.commit()
    result = None
    if decision == "approve":
        result = _reward_one(db, r.id, now)  # still voided if the top-up was refunded or an org closed meanwhile
        db.commit()
    db.refresh(r)
    return {**_admin_out(db, r), "result": result}
