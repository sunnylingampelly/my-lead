"""Super admin: the Agencies view (docs/AGENCY_MODEL.md 6.6). Every organization on the Agency plan with its clients,
client logins, this month's spend, wallet, brand and custom domains; and suspending or restoring a domain (a domain
used for abuse stops serving at once and its certificate is no longer renewed, because Caddy's ask URL refuses it)."""
from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import host_org
from app.core.errors import NotFound, ValidationFailed
from app.core.permissions import Role
from app.models import Application, Organization, OrganizationMember, User
from app.models.agency import AgencyBrand, AgencyDomain
from app.models.billing import Subscription, Wallet, WalletTransaction
from app.services import audit_service
from app.services.agency import budgets
from app.utils.time import utcnow


def _domain_out(d: AgencyDomain) -> dict:
    return {"id": d.id, "domain": d.domain, "status": d.status, "error": d.error,
            "verified_at": d.verified_at, "last_checked_at": d.last_checked_at}


def list_agencies(db: Session) -> dict:
    subs = list(db.scalars(select(Subscription).where(Subscription.plan == "agency")))
    ids = [s.organization_id for s in subs]
    if not ids:
        return {"agencies": [], "totals": {"agencies": 0, "clients": 0, "domains_active": 0}}
    orgs = {o.id: o for o in db.scalars(select(Organization).where(Organization.id.in_(ids)))}
    clients = dict(db.execute(select(Application.organization_id, func.count(Application.id))
                              .where(Application.organization_id.in_(ids), Application.kind == "client",
                                     Application.deleted_at.is_(None))
                              .group_by(Application.organization_id)).all())
    logins = dict(db.execute(select(OrganizationMember.organization_id, func.count(OrganizationMember.id))
                             .where(OrganizationMember.organization_id.in_(ids),
                                    OrganizationMember.role_key == Role.CLIENT.value)
                             .group_by(OrganizationMember.organization_id)).all())
    month_start = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    spend = dict(db.execute(select(WalletTransaction.organization_id, func.coalesce(func.sum(WalletTransaction.amount), 0))
                            .where(WalletTransaction.organization_id.in_(ids),
                                   WalletTransaction.type.in_(budgets.SPEND_TYPES),
                                   WalletTransaction.created_at >= month_start)
                            .group_by(WalletTransaction.organization_id)).all())
    wallets = {w.organization_id: w for w in db.scalars(select(Wallet).where(Wallet.organization_id.in_(ids)))}
    brands = {b.organization_id: b for b in db.scalars(select(AgencyBrand).where(AgencyBrand.organization_id.in_(ids)))}
    doms: dict[str, list] = defaultdict(list)
    for d in db.scalars(select(AgencyDomain).where(AgencyDomain.organization_id.in_(ids)).order_by(AgencyDomain.domain)):
        doms[d.organization_id].append(_domain_out(d))
    owners = dict(db.execute(select(OrganizationMember.organization_id, User.email)
                             .join(User, User.id == OrganizationMember.user_id)
                             .where(OrganizationMember.organization_id.in_(ids),
                                    OrganizationMember.role_key == Role.OWNER.value)).all())
    rows = []
    for s in subs:
        o = orgs.get(s.organization_id)
        if o is None:
            continue
        w = wallets.get(o.id)
        rows.append({
            "id": o.id, "name": o.name, "status": o.status, "owner_email": owners.get(o.id),
            "subscription_status": s.status, "client_slots": (s.custom_items or {}).get("clients"),
            "current_period_end": s.current_period_end,
            "clients": clients.get(o.id, 0), "client_logins": logins.get(o.id, 0),
            "spend_month": round(float(-(spend.get(o.id) or 0)), 2),
            "currency": w.currency if w else None, "balance": round(float(w.balance), 2) if w else None,
            "brand_name": brands[o.id].name if o.id in brands else None,
            "domains": doms.get(o.id, []),
        })
    rows.sort(key=lambda r: (-r["clients"], r["name"].lower()))
    return {"agencies": rows,
            "totals": {"agencies": len(rows), "clients": sum(r["clients"] for r in rows),
                       "domains_active": sum(1 for r in rows for d in r["domains"] if d["status"] == "active")}}


def set_domain_status(db: Session, admin: User, domain_id: str, suspend: bool, reason: str) -> dict:
    d = db.get(AgencyDomain, domain_id)
    if d is None:
        raise NotFound("Domain not found")
    if suspend:
        if d.status == "suspended":
            raise ValidationFailed("This domain is already suspended", code="ALREADY_SUSPENDED")
        d.status, d.error = "suspended", f"Suspended by Lead Orbit: {reason}"[:500]
    else:
        if d.status != "suspended":
            raise ValidationFailed("This domain isn't suspended", code="NOT_SUSPENDED")
        # Back to checking: it serves again only once its DNS records still prove it.
        d.status, d.error, d.verified_at = "pending", None, None
        from app.services.agency import domains

        domains.check(db, d)
    audit_service.record(db, "admin.agency_domain_suspended" if suspend else "admin.agency_domain_restored",
                         actor_user_id=admin.id, organization_id=d.organization_id, target_type="agency_domain",
                         target_id=d.id, summary=f"{d.domain}: {reason}"[:255], meta={"reason": reason})
    db.flush()
    host_org.clear()
    return _domain_out(d)
