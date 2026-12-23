"""Is a referred business really someone else? (services/referrals.py runs this before any credit is given.)

Each organization gets a fingerprint from what it has told us and how it paid: its people's email addresses, its
billing profile (PAN inside the GSTIN, UAE TRN, billing email, address), its paid top-ups (UPI ID, card, payer email
and phone, as the payment provider reported them), its website, and the IP addresses its people signed in from.
Two fingerprints are then compared:

* **strong** signals identify one person or one legal entity: the same PAN or TRN, the same email address (Gmail dots
  and any "+tag" ignored), the same UPI ID, the same payer phone. Any strong signal ends the referral.
* **weak** signals are common between genuinely separate businesses too (an office or co-working IP, a shared company
  email domain, the same website or card brand and last 4 digits, the same address): the referral waits for a super
  admin to approve or reject it.

Details are stored masked: enough for a person to judge the match, not a copy of anyone's data.
"""
import ipaddress
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Organization, OrganizationMember, User
from app.models.payment import BillingProfile, Payment
from app.models.user import UserSession

STRONG, WEAK = "strong", "weak"

# Free mailbox providers: a shared domain here says nothing about two businesses being linked.
FREE_MAIL = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.in", "ymail.com", "rocketmail.com",
    "outlook.com", "hotmail.com", "live.com", "msn.com", "outlook.in", "hotmail.co.in", "live.in",
    "icloud.com", "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com", "pm.me", "tutanota.com",
    "zoho.com", "zohomail.in", "zohomail.com", "rediffmail.com", "rediff.com", "gmx.com", "gmx.net", "mail.com",
    "yandex.com", "yandex.ru", "fastmail.com", "hey.com", "duck.com", "example.com",
}
GMAIL = {"gmail.com", "googlemail.com"}

LABELS = {
    "tax_id": "Same PAN or tax registration",
    "email": "Same email address",
    "upi": "Same UPI ID",
    "phone": "Same payer phone",
    "ip": "Signed in from the same network",
    "email_domain": "Same company email domain",
    "website": "Same website",
    "card": "Same card (brand and last 4 digits)",
    "address": "Same billing address",
}
STRENGTH = {"tax_id": STRONG, "email": STRONG, "upi": STRONG, "phone": STRONG,
            "ip": WEAK, "email_domain": WEAK, "website": WEAK, "card": WEAK, "address": WEAK}


def norm_email(email: str | None) -> str | None:
    """ravi.kumar+shop2@googlemail.com -> ravikumar@gmail.com: one mailbox, one value."""
    if not email or "@" not in email:
        return None
    local, _, domain = email.strip().lower().rpartition("@")
    local = local.split("+", 1)[0]
    if domain in GMAIL:
        local, domain = local.replace(".", ""), "gmail.com"
    return f"{local}@{domain}" if local else None


def _domain(email: str | None) -> str | None:
    d = (email or "").strip().lower().rpartition("@")[2]
    return d if d and d not in FREE_MAIL else None


def _site(url: str | None) -> str | None:
    if not url:
        return None
    host = (urlparse(url if "://" in url else f"https://{url}").hostname or "").lower()
    host = host.removeprefix("www.")
    return host if "." in host else None


def _pan(gstin: str | None) -> str | None:
    """An Indian GSTIN is state code (2) + PAN (10) + 3 characters: one PAN is one legal person."""
    g = re.sub(r"[^A-Z0-9]", "", (gstin or "").upper())
    return g[2:12] if len(g) == 15 else None


def _phone(v: str | None) -> str | None:
    digits = re.sub(r"\D", "", v or "")
    return digits[-10:] if len(digits) >= 10 else None


def _network(ip: str | None) -> str | None:
    """A public IPv4 address, or the /64 an IPv6 address belongs to (one home or office line). Private, loopback
    and reserved addresses say nothing and are skipped."""
    try:
        a = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return None
    if not a.is_global:
        return None
    return str(a) if a.version == 4 else str(ipaddress.ip_network(f"{a}/64", strict=False))


def _address(p: BillingProfile) -> str | None:
    words = re.sub(r"[^a-z0-9]", "", (p.address or "").lower())
    return f"{p.pin_code or ''}:{words[:40]}" if len(words) >= 8 else None


@dataclass
class Fingerprint:
    values: dict[str, set[str]] = field(default_factory=lambda: {k: set() for k in LABELS})

    def add(self, kind: str, value: str | None) -> None:
        if value:
            self.values[kind].add(value)


def fingerprint(db: Session, org_id: str, extra_user_ids: tuple[str, ...] = ()) -> Fingerprint:
    f = Fingerprint()
    user_ids = set(db.scalars(select(OrganizationMember.user_id).where(OrganizationMember.organization_id == org_id)))
    user_ids |= {u for u in extra_user_ids if u}
    for u in db.scalars(select(User).where(User.id.in_(user_ids or {""}))):
        f.add("email", norm_email(u.email))
        f.add("email_domain", _domain(u.email))
    for ip in db.scalars(select(UserSession.ip_address).where(UserSession.user_id.in_(user_ids or {""}))
                         .order_by(UserSession.created_at.desc()).limit(200)):
        f.add("ip", _network(ip))
    org = db.get(Organization, org_id)
    if org is not None:
        f.add("website", _site(org.website))
    prof = db.scalar(select(BillingProfile).where(BillingProfile.organization_id == org_id))
    if prof is not None:
        f.add("tax_id", _pan(prof.gstin))
        f.add("tax_id", f"TRN:{prof.trn.strip()}" if prof.trn and prof.trn.strip() else None)
        f.add("email", norm_email(prof.email))
        f.add("email_domain", _domain(prof.email))
        f.add("address", _address(prof))
    for meta in db.scalars(select(Payment.meta).where(Payment.organization_id == org_id, Payment.status == "paid")
                           .order_by(Payment.created_at.desc()).limit(50)):
        m = meta or {}
        detail = (m.get("method_detail") or "").strip()
        if m.get("method_label") == "UPI" and "@" in detail:
            f.add("upi", detail.lower())
        elif m.get("method_label") == "Card" and "•" in detail:
            f.add("card", detail.lower())
        f.add("email", norm_email(m.get("payer_email")))
        f.add("phone", _phone(m.get("payer_contact")))
    return f


def _mask(kind: str, v: str) -> str:
    if kind in ("email", "upi"):
        local, _, dom = v.partition("@")
        return f"{local[:2]}•••@{dom}"
    if kind == "phone":
        return f"••••••{v[-4:]}"
    if kind == "tax_id":
        return v[:3] + "•••" + v[-2:]
    if kind == "address":
        pin, _, words = v.partition(":")
        return f"PIN {pin or '?'}, {words[:6]}•••"
    if kind == "ip":
        return v.rsplit(".", 1)[0] + ".•" if "." in v else v.split(":", 2)[0] + ":•••/64"
    return v  # email domain, website, card brand + last 4: not personal on their own


def compare(a: Fingerprint, b: Fingerprint) -> list[dict]:
    """The signals two fingerprints share, strong ones first."""
    out = []
    for kind in LABELS:
        for v in sorted(a.values[kind] & b.values[kind])[:3]:
            out.append({"kind": kind, "strength": STRENGTH[kind], "label": LABELS[kind], "detail": _mask(kind, v)})
    return sorted(out, key=lambda s: s["strength"] != STRONG)


def linked_signals(db: Session, referrer_org_id: str, referred_org_id: str,
                   referred_user_id: str | None = None) -> list[dict]:
    return compare(fingerprint(db, referrer_org_id),
                   fingerprint(db, referred_org_id, (referred_user_id,) if referred_user_id else ()))
