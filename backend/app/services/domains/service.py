"""Buying and keeping domains inside Lead Orbit.

* Buying: the price (catalog.quote) is taken from the wallet first, then Namecheap registers the domain in Lead
  Orbit's account with WHOIS privacy where the extension allows it and Lead Orbit's DNS (so records can be edited
  here). A clear refusal refunds the wallet at once. No clear answer (timeout) leaves the domain "pending": the
  hourly job asks Namecheap and either activates it or refunds it, so money is never lost and a domain is never
  registered twice (registration is never retried).
* Registrant details are saved per organization (DomainContact) and reused for the next domain.
* Renewal: auto-renew (on by default, per domain) renews for a year DOMAIN_RENEW_DAYS_BEFORE days before expiry,
  paid from the wallet. Reminders go out at DOMAIN_REMINDER_DAYS (30, 7, 1) days before, saying whether it will
  auto-renew or the wallet is short. An expired domain can be reactivated for REACTIVATE_DAYS.
* Simulation (catalog.simulated): nothing is registered, the wallet is still charged so billing can be tried end
  to end; never in production.
"""
import math
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models.domains import Domain, DomainContact
from app.services import audit_service
from app.services.domains import catalog
from app.utils.time import utcnow

log = get_logger(__name__)
REACTIVATE_DAYS = 27  # Namecheap's renewal grace period is about 30 days
PENDING_GIVE_UP = timedelta(hours=2)
CONTACT_FIELDS = ("first_name", "last_name", "organization", "email", "phone", "address1", "address2", "city",
                  "state", "postal_code", "country")


def _wallet_currency(db: Session, organization_id: str) -> str:
    from app.services.billing import wallet as wl

    return wl.get_wallet(db, organization_id).currency


def _money(amount: Decimal, currency: str) -> str:
    sym = {"INR": "₹", "USD": "$", "AED": "AED "}.get(currency, f"{currency} ")
    return f"{sym}{amount:,.2f}".replace(".00", "")


# ------------------------------------------------------------------ status, search, contact


def status(db: Session, ctx) -> dict:
    ctx.require(Perm.SETTINGS_READ)
    from app.services.billing import wallet as wl

    w = wl.get_wallet(db, ctx.organization_id)
    contact = db.scalar(select(DomainContact).where(DomainContact.organization_id == ctx.organization_id))
    return {"available": catalog.is_open(), "simulated": catalog.simulated(), "currency": w.currency,
            "wallet_available": float(wl.available(db, w, ctx.application_id)),
            "contact": contact_out(contact) if contact else None,
            "renew_days_before": settings.DOMAIN_RENEW_DAYS_BEFORE, "reactivate_days": REACTIVATE_DAYS,
            "setup_hint": _setup_hint(ctx)}


def _setup_hint(ctx) -> str | None:
    """Why buying is off, for platform admins only (setting names, never values)."""
    if not getattr(ctx.user, "is_platform_admin", False):
        return None
    if catalog.is_open():
        if catalog.last_problem:
            return ("Platform admin: Namecheap refused Lead Orbit's account: " + catalog.last_problem
                    + ". Check the API key and user, that API access is on in Namecheap, and that this server's public "
                    "IPv4 is whitelisted there and saved under Admin → Platform keys → Domains.")
        return None
    labels = {"NAMECHEAP_API_USER": "Namecheap API user", "NAMECHEAP_API_KEY": "Namecheap API key",
              "NAMECHEAP_CLIENT_IP": "Namecheap whitelisted IP"}
    missing = settings.domains_missing
    if missing:
        return ("Platform admin: add " + ", ".join(labels[m] for m in missing)
                + " under Admin → Platform keys → Domains.")
    if settings.DOMAINS_MODE == "simulation":
        return "Platform admin: DOMAINS_MODE=simulation is set in the server's environment. Remove it or set it to live."
    return None


def search(db: Session, ctx, q: str) -> dict:
    ctx.require(Perm.SETTINGS_READ)
    catalog.require_open()
    return catalog.search(db, q, _wallet_currency(db, ctx.organization_id))


def contact_out(c: DomainContact) -> dict:
    return {f: getattr(c, f) for f in CONTACT_FIELDS}


def _clean_contact(data: dict) -> dict:
    import re

    out = {f: (str(data.get(f) or "").strip() or None) for f in CONTACT_FIELDS}
    for f in ("first_name", "last_name", "email", "phone", "address1", "city", "state", "postal_code", "country"):
        if not out[f]:
            raise ValidationFailed("Fill in every required owner detail", code="CONTACT_INCOMPLETE", details={"field": f})
    out["country"] = out["country"].upper()
    if not re.fullmatch(r"[A-Z]{2}", out["country"]):
        raise ValidationFailed("Choose the owner's country", code="CONTACT_INCOMPLETE", details={"field": "country"})
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", out["email"]):
        raise ValidationFailed("Enter a valid email address", code="CONTACT_INCOMPLETE", details={"field": "email"})
    digits = re.sub(r"[^\d+]", "", out["phone"])
    if not re.fullmatch(r"\+\d{8,15}", digits):
        raise ValidationFailed("Enter the phone number with its country code, like +91 98765 43210",
                               code="CONTACT_INCOMPLETE", details={"field": "phone"})
    out["phone"] = digits
    for f, n in (("first_name", 60), ("last_name", 60), ("organization", 120), ("address1", 120), ("address2", 120),
                 ("city", 60), ("state", 60), ("postal_code", 16)):
        if out[f]:
            out[f] = out[f][:n]
    return out


def save_contact(db: Session, ctx, data: dict) -> DomainContact:
    ctx.require(Perm.SETTINGS_WRITE)
    clean = _clean_contact(data)
    c = db.scalar(select(DomainContact).where(DomainContact.organization_id == ctx.organization_id))
    if c is None:
        c = DomainContact(organization_id=ctx.organization_id, **clean)
        db.add(c)
    else:
        for k, v in clean.items():
            setattr(c, k, v)
    db.flush()
    return c


def _registrar_contact(c: DomainContact):
    from app.providers.domains.namecheap import Contact

    # Namecheap's phone format: +CC.NUMBER (country codes are 1-3 digits; India and most callers here are +91).
    p = c.phone.lstrip("+")
    cc = "91" if p.startswith("91") and len(p) == 12 else ("1" if p.startswith("1") and len(p) == 11 else p[:2])
    return Contact(first_name=c.first_name, last_name=c.last_name, address1=c.address1, city=c.city, state=c.state,
                   postal_code=c.postal_code, country=c.country, phone=f"+{cc}.{p[len(cc):]}", email=c.email,
                   organization=c.organization or "", address2=c.address2 or "")


# ------------------------------------------------------------------ buying


def _charge(db: Session, d: Domain, key: str, amount: Decimal, currency: str, description: str) -> bool:
    from app.services.billing import subscriptions

    return subscriptions.charge_recurring(db, d.organization_id, key=key, amount=amount, currency=currency,
                                          description=description, application_id=d.application_id,
                                          reference_type="domain", reference_id=d.id)


def _refund(db: Session, d: Domain, key: str, reason: str) -> None:
    """Give back what the ledger entry under `key` took (once)."""
    from app.models.billing import WalletTransaction
    from app.services.billing import wallet as wl

    w = wl.get_wallet(db, d.organization_id)
    tx = db.scalar(select(WalletTransaction).where(WalletTransaction.wallet_id == w.id,
                                                   WalletTransaction.idempotency_key == f"recurring:{key}"))
    if tx is None or tx.amount >= 0:
        return
    wl.post(db, w, "refund", -tx.amount, description=f"Refund: {d.name} ({reason})"[:255],
            idempotency_key=f"refund:{key}", application_id=tx.application_id, reference_type="domain",
            reference_id=d.id)


def _notify(db: Session, d: Domain, type_: str, title: str, body: str, level: str = "info") -> None:
    from app.services.forms.service import members_with
    from app.services.notification_service import notify

    if not d.application_id:
        return
    for uid in members_with(db, d.organization_id, d.application_id, Perm.SETTINGS_WRITE):
        notify(db, uid, type_=type_, title=title, body=body, link=f"/apps/{d.application_id}/domains/{d.id}",
               level=level, organization_id=d.organization_id, application_id=d.application_id)


def buy(db: Session, ctx, *, domain: str, years: int = 1, auto_renew: bool = True, contact: dict | None = None
        ) -> Domain:
    """Charge the wallet, then register. Commits (twice: the charge is saved before Namecheap is asked)."""
    from app.services.agency import budgets
    from app.services.billing import wallet as wl

    ctx.require(Perm.SETTINGS_WRITE)
    catalog.require_open()
    sld, tld = catalog.check_name(domain)
    name = f"{sld}.{tld}"
    years = max(catalog.min_years(tld), min(int(years or 1), catalog.MAX_YEARS))
    c = save_contact(db, ctx, contact) if contact else db.scalar(
        select(DomainContact).where(DomainContact.organization_id == ctx.organization_id))
    if c is None:
        raise ValidationFailed("Add the owner's details first", code="CONTACT_REQUIRED")
    old = db.scalar(select(Domain).where(Domain.name == name))
    if old is not None and old.status != "failed":
        raise ValidationFailed(f"{name} is already registered.", code="DOMAIN_TAKEN")
    a = catalog.availability(db, name)
    if a.get("premium"):
        raise ValidationFailed(f"{name} is a premium name, which we don't sell. Try another name.",
                               code="DOMAIN_PREMIUM")
    if not a.get("available"):
        raise ValidationFailed(f"{name} was just taken. Try another name.", code="DOMAIN_TAKEN")
    w = wl.get_wallet(db, ctx.organization_id)
    q = catalog.quote(tld, w.currency, years)
    if wl.available(db, w, ctx.application_id) < q["total"]:
        raise ValidationFailed(f"Add money to your wallet first: {name} costs {_money(q['total'], w.currency)}.",
                               code="INSUFFICIENT_BALANCE", details={"price": float(q["total"])})
    budgets.require(db, ctx.organization_id, ctx.application_id, q["total"])
    if old is not None:
        db.delete(old)
        db.flush()
    live = not catalog.simulated()
    d = Domain(organization_id=ctx.organization_id, application_id=ctx.application_id, name=name, tld=tld,
               status="pending", provider="namecheap" if live else "simulation", years=years, auto_renew=auto_renew,
               privacy=tld not in catalog.NO_PRIVACY, locked=True, premium=False,
               renew_price=q["renew_price"], currency=w.currency, nameservers=[], created_by_id=ctx.user.id)
    db.add(d)
    db.flush()
    key = f"domain_buy:{d.id}"
    term = f"{years} year{'s' if years > 1 else ''}"
    if not _charge(db, d, key, q["total"], w.currency, f"Domain {name} ({term})"):
        db.rollback()
        raise ValidationFailed(f"Add money to your wallet first: {name} costs {_money(q['total'], w.currency)}.",
                               code="INSUFFICIENT_BALANCE")
    budgets.after_charge(db, ctx.organization_id, ctx.application_id, w.currency)
    audit_service.record(db, "domain.bought", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=ctx.application_id, target_type="domain", target_id=d.id,
                         summary=f"Bought {name} for {term} ({_money(q['total'], w.currency)})")
    db.commit()  # the money is taken before the registry is asked: a crash after this leaves "pending", not a gift
    did = d.id
    if not live:
        _activate(d, years, None)
        db.commit()
        return db.get(Domain, did)
    from app.providers.domains.namecheap import RegistrarError, RegistrarUnavailable

    try:
        res = catalog.client().create(name, years, _registrar_contact(c), privacy=d.privacy,
                                      eap_fee=a.get("eap_fee") or None)
    except RegistrarError as exc:
        log.warning("domain_register_refused", domain=name, error=str(exc)[:200], number=exc.number)
        _refund(db, d, key, "not registered")
        d.status = "failed"
        db.commit()
        raise ValidationFailed(f"{name} couldn't be registered, so nothing was charged (your wallet was refunded). "
                               "Try another name.", code="REGISTER_FAILED") from exc
    except (RegistrarUnavailable, ValueError) as exc:
        log.error("domain_register_unclear", domain=name, error=str(exc)[:200])
        return db.get(Domain, did)  # stays pending: reconcile() settles it
    d.provider_ref = str(res.get("domain_id") or "")[:40] or None
    _activate(d, years, _expiry(name))
    db.commit()
    return db.get(Domain, did)


def _expiry(name: str) -> datetime | None:
    try:
        return catalog.client().get_info(name).get("expires")
    except catalog.registrar_errors():
        return None


def _activate(d: Domain, years: int, expires: datetime | None) -> None:
    now = utcnow()
    d.status, d.registered_at = "active", d.registered_at or now
    d.expires_at = expires or (now + timedelta(days=365 * years))
    if d.records is None:
        d.records = default_records(d.name)


def default_records(name: str) -> list[dict]:
    """What Namecheap puts on a new domain: a parking page."""
    return [{"name": "www", "type": "CNAME", "value": "parkingpage.namecheap.com.", "priority": 10, "ttl": 1800},
            {"name": "@", "type": "URL", "value": f"http://www.{name}/", "priority": 10, "ttl": 1800}]


def reconcile(db: Session, d: Domain, now: datetime) -> None:
    """A purchase without a clear answer: active if Namecheap has it in Lead Orbit's account, refunded when it
    still doesn't after PENDING_GIVE_UP."""
    from app.providers.domains.namecheap import NOT_OURS, RegistrarError

    try:
        info = catalog.client().get_info(d.name)
    except RegistrarError as exc:
        if exc.number in NOT_OURS and d.created_at <= now - PENDING_GIVE_UP:
            _refund(db, d, f"domain_buy:{d.id}", "not registered")
            d.status = "failed"
            _notify(db, d, "domain_failed", f"{d.name} couldn't be registered",
                    "Nothing was charged: the price was refunded to your wallet.", "warning")
        return
    except catalog.registrar_errors():
        return
    d.provider_ref = str(info.get("domain_id") or "")[:40] or None
    _activate(d, d.years, info.get("expires"))
    _notify(db, d, "domain_ready", f"{d.name} is yours", "Your domain is registered and ready to use.")


# ------------------------------------------------------------------ viewing and settings


def get(db: Session, ctx, domain_id: str) -> Domain:
    d = db.get(Domain, domain_id) if domain_id else None
    if d is None or d.application_id != ctx.application_id or d.status == "failed":
        raise NotFound("Domain not found")
    return d


def list_domains(db: Session, ctx) -> list[Domain]:
    ctx.require(Perm.SETTINGS_READ)
    return list(db.scalars(select(Domain).where(Domain.application_id == ctx.application_id,
                                                Domain.status != "failed").order_by(Domain.expires_at)))


def days_left(d: Domain, now: datetime | None = None) -> int | None:
    if d.expires_at is None:
        return None
    return math.ceil((d.expires_at - (now or utcnow())).total_seconds() / 86400)


def renewal_quote(db: Session, d: Domain, years: int = 1) -> dict:
    return catalog.quote(d.tld, _wallet_currency(db, d.organization_id), years, action="RENEW")


def out(db: Session, d: Domain, *, detail: bool = False) -> dict:
    left = days_left(d)
    phase = d.status
    if d.status == "active" and left is not None and left <= 30:
        phase = "expiring"
    if d.status == "expired" and left is not None and left < -REACTIVATE_DAYS:
        phase = "lost"
    row = {"id": d.id, "name": d.name, "tld": d.tld, "status": d.status, "phase": phase, "provider": d.provider,
           "registered_at": d.registered_at.isoformat() if d.registered_at else None,
           "expires_at": d.expires_at.isoformat() if d.expires_at else None, "days_left": left,
           "auto_renew": d.auto_renew, "privacy": d.privacy, "locked": d.locked, "premium": d.premium,
           "renew_price": float(d.renew_price) if d.renew_price is not None else None, "currency": d.currency,
           "custom_nameservers": list(d.nameservers or []),
           "renewal_problem": d.renewal_error if d.renewal_failed_at else None,
           "auto_renew_on": (d.expires_at - timedelta(days=settings.DOMAIN_RENEW_DAYS_BEFORE)).isoformat()
           if d.expires_at and d.auto_renew else None}
    if detail:
        try:
            q = renewal_quote(db, d)
            row["renew_price"], row["currency"] = float(q["renew_price"]), q["currency"]
        except ValidationFailed:
            pass
    return row


def set_auto_renew(db: Session, ctx, domain_id: str, on: bool) -> Domain:
    ctx.require(Perm.SETTINGS_WRITE)
    d = get(db, ctx, domain_id)
    d.auto_renew = bool(on)
    if on:
        d.renewal_failed_at, d.renewal_error = None, None
    audit_service.record(db, "domain.auto_renew", actor_user_id=ctx.user.id, organization_id=d.organization_id,
                         application_id=d.application_id, target_type="domain", target_id=d.id,
                         summary=f"Auto-renew {'on' if on else 'off'} for {d.name}")
    return d


def set_lock(db: Session, ctx, domain_id: str, locked: bool) -> Domain:
    ctx.require(Perm.SETTINGS_WRITE)
    d = _active(get(db, ctx, domain_id))
    if d.provider == "namecheap":
        try:
            catalog.client().set_lock(d.name, locked)
        except catalog.registrar_errors() as exc:
            raise catalog.unavailable(exc) from exc
    d.locked = bool(locked)
    audit_service.record(db, "domain.lock", actor_user_id=ctx.user.id, organization_id=d.organization_id,
                         application_id=d.application_id, target_type="domain", target_id=d.id,
                         summary=f"Transfer lock {'on' if locked else 'off'} for {d.name}")
    return d


def _active(d: Domain) -> Domain:
    if d.status == "pending":
        raise ValidationFailed("We're still confirming this domain with the registry. Try again in a few minutes.",
                               code="DOMAIN_PENDING")
    if d.status != "active":
        raise ValidationFailed("Renew this domain first.", code="DOMAIN_EXPIRED")
    return d


def set_nameservers(db: Session, ctx, domain_id: str, nameservers: list[str] | None) -> Domain:
    """Custom nameservers (2 to 6), or None/[] for Lead Orbit's DNS again (records are then edited here)."""
    import re

    ctx.require(Perm.SETTINGS_WRITE)
    d = _active(get(db, ctx, domain_id))
    ns = [n.strip().lower().rstrip(".") for n in (nameservers or []) if n and n.strip()]
    ns = list(dict.fromkeys(ns))
    if ns and not 2 <= len(ns) <= 6:
        raise ValidationFailed("Enter 2 to 6 nameservers", code="INVALID_NAMESERVERS")
    host = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
    if any(not host.match(n) for n in ns):
        raise ValidationFailed("A nameserver looks wrong: use names like ns1.example.com", code="INVALID_NAMESERVERS")
    if d.provider == "namecheap":
        try:
            if ns:
                catalog.client().set_custom_nameservers(d.name, ns)
            else:
                catalog.client().set_default_nameservers(d.name)
        except catalog.registrar_errors() as exc:
            raise catalog.unavailable(exc) from exc
    d.nameservers = ns
    audit_service.record(db, "domain.nameservers", actor_user_id=ctx.user.id, organization_id=d.organization_id,
                         application_id=d.application_id, target_type="domain", target_id=d.id,
                         summary=f"{d.name} now uses " + (", ".join(ns) if ns else "Lead Orbit's DNS"))
    return d


# ------------------------------------------------------------------ renewing


def _renew(db: Session, d: Domain, years: int, *, actor_id: str | None, reason: str) -> str:
    """Charge and renew (or reactivate an expired domain). Returns "renewed", "wallet", "failed" or "confirming".
    Commits once the charge is recorded."""
    currency = _wallet_currency(db, d.organization_id)
    q = catalog.quote(d.tld, currency, years, action="RENEW")
    key = f"domain_renew:{d.id}:{(d.expires_at or utcnow()).date().isoformat()}:{years}"
    if not _charge(db, d, key, q["total"], currency,
                   f"Domain {d.name} renewal ({years} year{'s' if years > 1 else ''})"):
        return "wallet"
    from app.services.agency import budgets

    budgets.after_charge(db, d.organization_id, d.application_id, currency)
    old_expiry = d.expires_at
    d.renew_price, d.currency = q["renew_price"], currency
    db.commit()
    if d.provider == "namecheap":
        from app.providers.domains.namecheap import RegistrarError, RegistrarUnavailable

        expired = d.status == "expired"
        try:
            if expired:
                catalog.client().reactivate(d.name, years)
            else:
                catalog.client().renew(d.name, years)
        except RegistrarError as exc:
            log.warning("domain_renew_refused", domain=d.name, error=str(exc)[:200], number=exc.number)
            _refund(db, d, key, "renewal refused")
            d.renewal_failed_at, d.renewal_error = utcnow(), "The registry refused the renewal"
            db.commit()
            return "failed"
        except (RegistrarUnavailable, ValueError):
            d.renewal_failed_at, d.renewal_error = utcnow(), f"confirming:{key}"
            db.commit()
            return "confirming"
        new = _expiry(d.name)
    else:
        new = None
    # The registry's date when it has one; otherwise a year on from the old expiry (renewing in the grace period
    # also counts from the old date).
    d.expires_at = new if new and (not old_expiry or new > old_expiry) else (old_expiry or utcnow()) + timedelta(
        days=365 * years)
    d.status, d.renewal_failed_at, d.renewal_error, d.last_reminder_days = "active", None, None, None
    audit_service.record(db, "domain.renewed", actor_user_id=actor_id, organization_id=d.organization_id,
                         application_id=d.application_id, target_type="domain", target_id=d.id,
                         summary=f"Renewed {d.name} for {years} year{'s' if years > 1 else ''} ({reason}), "
                                 f"{_money(q['total'], currency)}")
    db.commit()
    return "renewed"


def renew_now(db: Session, ctx, domain_id: str, years: int = 1) -> Domain:
    ctx.require(Perm.SETTINGS_WRITE)
    catalog.require_open()
    d = get(db, ctx, domain_id)
    if d.status == "pending":
        _active(d)
    if d.status == "expired" and (days_left(d) or 0) < -REACTIVATE_DAYS:
        raise ValidationFailed("This domain expired too long ago to renew here. Contact support.",
                               code="DOMAIN_LOST")
    if d.renewal_error and d.renewal_error.startswith("confirming:"):
        raise ValidationFailed("A renewal is being confirmed with the registry. Check again in a few minutes.",
                               code="RENEWAL_PENDING")
    years = max(1, min(int(years or 1), catalog.MAX_YEARS))
    did = d.id
    res = _renew(db, d, years, actor_id=ctx.user.id, reason="renewed by hand")
    if res == "wallet":
        q = catalog.quote(d.tld, _wallet_currency(db, d.organization_id), years, action="RENEW")
        raise ValidationFailed(f"Add money to your wallet first: the renewal costs {_money(q['total'], q['currency'])}.",
                               code="INSUFFICIENT_BALANCE")
    if res == "failed":
        raise ValidationFailed("The registry didn't renew the domain. Nothing was charged; try again later.",
                               code="RENEW_FAILED")
    return db.get(Domain, did)


def _confirm_renewal(db: Session, d: Domain, now: datetime) -> None:
    """A renewal without a clear answer: done when the expiry moved, refunded after an hour if it didn't."""
    key = d.renewal_error.split(":", 1)[1]
    new = _expiry(d.name)
    if new and d.expires_at and new > d.expires_at + timedelta(days=30):
        d.expires_at, d.status, d.renewal_failed_at, d.renewal_error = new, "active", None, None
        d.last_reminder_days = None
    elif d.renewal_failed_at and d.renewal_failed_at <= now - timedelta(hours=1):
        _refund(db, d, key, "renewal not confirmed")
        d.renewal_error = "The registry didn't confirm the renewal"


def _remind(db: Session, d: Domain, left: int, now: datetime) -> None:
    from app.services.billing import wallet as wl

    due = [r for r in sorted(settings.DOMAIN_REMINDER_DAYS) if left <= r]
    if not due or (d.last_reminder_days is not None and d.last_reminder_days <= due[0]):
        return
    d.last_reminder_days = due[0]
    when = d.expires_at.strftime("%d %b %Y")
    try:
        q = catalog.quote(d.tld, _wallet_currency(db, d.organization_id), 1, action="RENEW")
    except ValidationFailed:
        return
    price = _money(q["total"], q["currency"])
    if d.auto_renew and d.application_id:
        w = wl.get_wallet(db, d.organization_id)
        short = wl.available(db, w, d.application_id) < q["total"]
        body = (f"It renews automatically for {price}, but your wallet doesn't have enough. Top up before "
                f"{(d.expires_at - timedelta(days=settings.DOMAIN_RENEW_DAYS_BEFORE)).strftime('%d %b')} to keep it."
                if short else f"It renews automatically for {price} from your wallet. Nothing to do.")
        level = "warning" if short else "info"
    else:
        body, level = f"Auto-renew is off. Renew it ({price} a year) to keep the domain.", "warning"
    _notify(db, d, "domain_expiring", f"{d.name} expires on {when}", body, level)


def _tick(db: Session, d: Domain, now: datetime) -> None:
    if d.status == "pending":
        if d.provider == "namecheap":
            reconcile(db, d, now)
        return
    if d.renewal_error and d.renewal_error.startswith("confirming:"):
        _confirm_renewal(db, d, now)
        return
    left = days_left(d, now)
    if left is None:
        return
    if d.status == "active" and d.expires_at <= now:
        d.status = "expired"
        _notify(db, d, "domain_expired", f"{d.name} has expired",
                f"Websites and email on it stop working. Renew it within {REACTIVATE_DAYS} days to get it back.",
                "warning")
        return
    if d.status != "active":
        return
    _remind(db, d, left, now)
    retry_ok = d.renewal_failed_at is None or d.renewal_failed_at <= now - timedelta(hours=23)
    if d.auto_renew and d.application_id and left <= settings.DOMAIN_RENEW_DAYS_BEFORE and retry_ok:
        first_failure = d.renewal_failed_at is None
        res = _renew(db, d, 1, actor_id=None, reason="auto-renew")
        if res == "wallet":
            d.renewal_failed_at, d.renewal_error = now, "Your wallet didn't have enough for the renewal"
            if first_failure:
                _notify(db, d, "domain_renewal_failed", f"{d.name} couldn't be renewed",
                        "Your wallet didn't have enough. Top up and we'll try again within a day, or renew it now.",
                        "warning")


def renew_due(db: Session, now: datetime | None = None) -> int:
    """Hourly: settle unclear purchases and renewals, send reminders, auto-renew, mark expired domains. One failing
    domain never stops the others."""
    from sqlalchemy import or_

    now = now or utcnow()
    horizon = now + timedelta(days=max(settings.DOMAIN_REMINDER_DAYS + [settings.DOMAIN_RENEW_DAYS_BEFORE]) + 1)
    ids = list(db.scalars(select(Domain.id).where(or_(
        Domain.status == "pending",
        Domain.renewal_error.like("confirming:%"),
        (Domain.status == "active") & (Domain.expires_at <= horizon)))))
    done = 0
    for did in ids:
        try:
            d = db.get(Domain, did)
            if d is not None:
                _tick(db, d, now)
                done += 1
            db.commit()
        except Exception:  # noqa: BLE001 - e.g. no exchange rate, or the registry down
            db.rollback()
            log.exception("domain_tick_failed", domain_id=did)
    return done
