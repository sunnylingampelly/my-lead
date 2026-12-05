"""Prospecting for the API: searches, the company list and detail, do-not-contact, and promoting prospects into
the CRM (a CRM company plus contacts with source "Prospecting" and NO marketing consent: prospects are only
reachable by one-to-one outreach, never by marketing campaigns)."""
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.permissions import Perm
from app.models.prospects import (
    ProspectCompany,
    ProspectExclusion,
    ProspectPerson,
    ProspectRun,
    ProspectSearch,
    ProspectSignal,
)
from app.schemas.prospects import SearchCreate, SearchUpdate
from app.services import audit_service
from app.services.prospects import emails as em
from app.services.prospects import engine
from app.services.prospects.extract import domain_of
from app.services.tenancy import AppContext
from app.utils.time import utcnow


def _audit(db: Session, ctx: AppContext, action: str, kind: str, rid: str, summary: str) -> None:
    audit_service.record(db, action, actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type=kind, target_id=rid, summary=summary[:255])


# ------------------------------------------------------------------ meta

def meta(db: Session, ctx: AppContext) -> dict:
    ctx.require(Perm.CRM_READ)
    from app.services.billing import wallet as wl

    w = wl.get_wallet(db, ctx.organization_id)
    live = engine.live()
    has_dfs = bool(settings.DATAFORSEO_LOGIN and settings.DATAFORSEO_PASSWORD)
    return {
        "live": live,
        "sources": {"dataforseo": has_dfs and live, "osm": live},
        "default_source": "simulated" if not live else ("dataforseo" if has_dfs else "osm"),
        "verifiers": em.verifiers_configured() if live else ["simulated"],
        "currency": w.currency,
        "prices": {"company": float(engine.price(db, ctx.organization_id, "company", w)),
                   "verification": float(engine.price(db, ctx.organization_id, "verification", w))} if live
        else {"company": 0.0, "verification": 0.0},
        "counts": engine.counts(db, ctx.application_id),
        "title_presets": ["Founder", "Owner", "CEO", "Managing Director", "Director", "Head of Marketing",
                          "Marketing Manager", "Head of Sales", "Operations Manager", "Partner"],
    }


# ------------------------------------------------------------------ searches

def search_out(db: Session, s: ProspectSearch) -> dict:
    last = db.scalars(select(ProspectRun).where(ProspectRun.search_id == s.id)
                      .order_by(ProspectRun.started_at.desc())).first()
    return {"id": s.id, "name": s.name, "status": s.status, "criteria": s.criteria, "source": s.source,
            "max_per_run": s.max_per_run, "schedule": s.schedule, "auto_verify": s.auto_verify,
            "companies_found": s.companies_found, "last_run_at": s.last_run_at, "next_run_at": s.next_run_at,
            "created_at": s.created_at,
            "last_run": {"status": last.status, "source": last.source, "simulated": last.simulated,
                         "found": last.found, "new_companies": last.new_companies, "error": last.error,
                         "started_at": last.started_at, "finished_at": last.finished_at} if last else None}


def _search(db: Session, ctx: AppContext, search_id: str) -> ProspectSearch:
    s = db.get(ProspectSearch, search_id)
    if s is None or s.application_id != ctx.application_id:
        raise NotFound("Search not found")
    return s


def list_searches(db: Session, ctx: AppContext) -> list[dict]:
    ctx.require(Perm.CRM_READ)
    rows = db.scalars(select(ProspectSearch).where(ProspectSearch.application_id == ctx.application_id)
                      .order_by(ProspectSearch.created_at.desc())).all()
    return [search_out(db, s) for s in rows]


def create_search(db: Session, ctx: AppContext, body: SearchCreate) -> ProspectSearch:
    ctx.require(Perm.CRM_WRITE)
    from app.services.billing import plans

    plans.require_feature(db, ctx.organization_id, "prospects")
    if body.source == "dataforseo" and not (settings.DATAFORSEO_LOGIN and settings.DATAFORSEO_PASSWORD) \
            and engine.live():
        raise ValidationFailed("DataForSEO isn't connected on this platform yet; use Automatic",
                               code="SOURCE_NOT_CONFIGURED")
    s = ProspectSearch(organization_id=ctx.organization_id, application_id=ctx.application_id, name=body.name.strip(),
                       criteria=body.criteria.model_dump(), source=body.source, max_per_run=body.max_per_run,
                       schedule=body.schedule, auto_verify=body.auto_verify, created_by_id=ctx.user.id,
                       next_run_at=engine.next_run(body.schedule))
    db.add(s)
    db.flush()
    _audit(db, ctx, "prospect_search.created", "prospect_search", s.id, f"Created prospect search {s.name}")
    return s


def update_search(db: Session, ctx: AppContext, search_id: str, body: SearchUpdate) -> ProspectSearch:
    ctx.require(Perm.CRM_WRITE)
    s = _search(db, ctx, search_id)
    data = body.model_dump(exclude_unset=True)
    if "criteria" in data and body.criteria is not None:
        s.criteria = body.criteria.model_dump()
    for k in ("name", "source", "max_per_run", "auto_verify", "status"):
        if data.get(k) is not None:
            setattr(s, k, data[k])
    if data.get("schedule"):
        s.schedule = data["schedule"]
        s.next_run_at = engine.next_run(s.schedule)
    return s


def delete_search(db: Session, ctx: AppContext, search_id: str) -> None:
    ctx.require(Perm.CRM_WRITE)
    s = _search(db, ctx, search_id)
    _audit(db, ctx, "prospect_search.deleted", "prospect_search", s.id, f"Deleted prospect search {s.name}")
    db.delete(s)  # companies stay (search_id is set to NULL)


def start_run(db: Session, ctx: AppContext, search_id: str) -> ProspectSearch:
    ctx.require(Perm.CRM_WRITE)
    from app.services.billing import plans

    plans.require_feature(db, ctx.organization_id, "prospects")
    s = _search(db, ctx, search_id)
    running = db.scalar(select(func.count()).select_from(ProspectRun).where(
        ProspectRun.search_id == s.id, ProspectRun.status == "running"))
    if running:
        raise Conflict("This search is already running", code="ALREADY_RUNNING")
    if s.status == "paused":
        s.status = "active"
    return s


# ------------------------------------------------------------------ companies

def _people(db: Session, ids: list[str]) -> dict[str, list[ProspectPerson]]:
    out: dict[str, list[ProspectPerson]] = {}
    if ids:
        for p in db.scalars(select(ProspectPerson).where(ProspectPerson.company_id.in_(ids))
                            .order_by(ProspectPerson.created_at)):
            out.setdefault(p.company_id, []).append(p)
    return out


def person_out(p: ProspectPerson) -> dict:
    return {"id": p.id, "full_name": p.full_name, "title": p.title, "seniority": p.seniority, "email": p.email,
            "email_source": p.email_source, "email_status": p.email_status, "verifier": p.verifier,
            "verified_at": p.verified_at, "source_url": p.source_url, "status": p.status, "contact_id": p.contact_id}


def company_out(c: ProspectCompany, people: list[ProspectPerson], signals: list[ProspectSignal] | None = None) -> dict:
    best = people[0] if people else None
    order = {"verified": 0, "risky": 1, "guess": 2, "unknown": 3, "invalid": 4, "none": 5}
    best_email = min((p for p in people if p.email), key=lambda p: order.get(p.email_status, 9), default=None)
    out = {"id": c.id, "name": c.name, "domain": c.domain, "website": c.website, "phone": c.phone,
           "address": c.address, "city": c.city, "country": c.country, "category": c.category, "rating": c.rating,
           "reviews": c.reviews, "source": c.source, "matched_keyword": c.matched_keyword, "description": c.description,
           "tech": c.tech or [], "research_status": c.research_status, "research_error": c.research_error,
           "researched_at": c.researched_at, "status": c.status, "fit_score": c.fit_score,
           "crm_company_id": c.crm_company_id, "search_id": c.search_id, "created_at": c.created_at,
           "decision_maker": person_out(best) if best else None,
           "email_status": best_email.email_status if best_email else "none",
           "people_count": len(people)}
    if signals is not None:
        out["signals"] = [{"id": s.id, "code": s.code, "label": s.label, "value": s.value, "confidence": s.confidence,
                           "evidence_url": s.evidence_url} for s in signals]
        out["people"] = [person_out(p) for p in people]
    return out


def list_companies(db: Session, ctx: AppContext, *, page: int, page_size: int, search_id: str | None, q: str | None,
                   status: str | None, min_score: int | None, email: str | None, signal: str | None) -> dict:
    ctx.require(Perm.CRM_READ)
    stmt = select(ProspectCompany).where(ProspectCompany.application_id == ctx.application_id)
    if search_id:
        stmt = stmt.where(ProspectCompany.search_id == search_id)
    if status == "excluded":
        stmt = stmt.where(ProspectCompany.status == "excluded")
    elif status in ("new", "promoted"):
        stmt = stmt.where(ProspectCompany.status == status)
    else:
        stmt = stmt.where(ProspectCompany.status != "excluded")
    if q:
        like = f"%{q.strip()[:80]}%"
        stmt = stmt.where(or_(ProspectCompany.name.ilike(like), ProspectCompany.domain.ilike(like),
                              ProspectCompany.city.ilike(like)))
    if min_score:
        stmt = stmt.where(ProspectCompany.fit_score >= min_score)
    if email in ("verified", "risky", "guess"):
        stmt = stmt.where(ProspectCompany.id.in_(select(ProspectPerson.company_id).where(
            ProspectPerson.application_id == ctx.application_id, ProspectPerson.email_status == email)))
    if signal:
        stmt = stmt.where(ProspectCompany.id.in_(select(ProspectSignal.company_id).where(
            ProspectSignal.application_id == ctx.application_id, ProspectSignal.code == signal)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(ProspectCompany.fit_score.desc(), ProspectCompany.created_at.desc())
                      .offset((page - 1) * page_size).limit(page_size)).all()
    ppl = _people(db, [c.id for c in rows])
    sig: dict[str, list[str]] = {}
    if rows:
        for cid, label in db.execute(select(ProspectSignal.company_id, ProspectSignal.label).where(
                ProspectSignal.company_id.in_([c.id for c in rows]))):
            sig.setdefault(cid, []).append(label)
    items = []
    for c in rows:
        o = company_out(c, ppl.get(c.id, []))
        o["signal_labels"] = sig.get(c.id, [])[:6]
        items.append(o)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def _company(db: Session, ctx: AppContext, company_id: str) -> ProspectCompany:
    c = db.get(ProspectCompany, company_id)
    if c is None or c.application_id != ctx.application_id:
        raise NotFound("Company not found")
    return c


def get_company(db: Session, ctx: AppContext, company_id: str) -> dict:
    ctx.require(Perm.CRM_READ)
    c = _company(db, ctx, company_id)
    signals = db.scalars(select(ProspectSignal).where(ProspectSignal.company_id == c.id)
                         .order_by(ProspectSignal.confidence.desc())).all()
    return company_out(c, _people(db, [c.id]).get(c.id, []), list(signals))


def research_again(db: Session, ctx: AppContext, company_id: str) -> ProspectCompany:
    ctx.require(Perm.CRM_WRITE)
    c = _company(db, ctx, company_id)
    if c.status == "excluded":
        raise ValidationFailed("This company is on the do-not-contact list", code="EXCLUDED")
    search = db.get(ProspectSearch, c.search_id) if c.search_id else None
    engine.research(db, c, search.criteria if search else None)
    return c


def verify_person(db: Session, ctx: AppContext, person_id: str) -> ProspectPerson:
    ctx.require(Perm.CRM_WRITE)
    p = db.get(ProspectPerson, person_id)
    if p is None or p.application_id != ctx.application_id:
        raise NotFound("Person not found")
    if p.email and engine.excluded(db, ctx.application_id, email=p.email):
        raise ValidationFailed("This address is on the do-not-contact list", code="EXCLUDED")
    engine.verify_person(db, p)
    return p


def exclude_company(db: Session, ctx: AppContext, company_id: str, reason: str | None) -> ProspectCompany:
    ctx.require(Perm.CRM_WRITE)
    c = _company(db, ctx, company_id)
    add_exclusion(db, ctx, c.domain, reason or "Excluded from prospects")
    c.status, c.fit_score = "excluded", 0
    for p in db.scalars(select(ProspectPerson).where(ProspectPerson.company_id == c.id)):
        if p.status == "new":
            p.status = "excluded"
    return c


def promote_company(db: Session, ctx: AppContext, company_id: str) -> dict:
    """Add the company and its people (with an email) to the CRM. No marketing consent is recorded."""
    ctx.require(Perm.CRM_WRITE)
    from app.schemas.audience import ContactCreate
    from app.schemas.crm import CompanyCreate
    from app.services.audience.contacts import create_contact
    from app.services.crm.companies import create_company

    c = _company(db, ctx, company_id)
    if c.status == "excluded":
        raise ValidationFailed("This company is on the do-not-contact list", code="EXCLUDED")
    if not c.crm_company_id:
        try:
            crm = create_company(db, ctx, CompanyCreate(
                name=c.name[:200], domain=c.domain, website=(c.website or None) and c.website[:255],
                country=c.country, city=c.city, address=c.address, description=(c.description or None) and
                c.description[:5000], industry=(c.category or None) and c.category[:100]))
            c.crm_company_id = crm.id
        except Conflict as exc:
            dupes = (exc.details or {}).get("duplicates") or []
            if not dupes:
                raise
            c.crm_company_id = dupes[0]["id"]
    added, linked = 0, 0
    for p in db.scalars(select(ProspectPerson).where(ProspectPerson.company_id == c.id,
                                                     ProspectPerson.status == "new")):
        if not p.email or p.email_status == "invalid":
            continue
        try:
            contact = create_contact(db, ctx, ContactCreate(
                first_name=p.first_name, last_name=p.last_name, email=p.email, company_id=c.crm_company_id,
                source="Prospecting", city=c.city, lifecycle_stage="lead",
                attributes={}))
            p.contact_id = contact.id
            added += 1
        except Conflict as exc:
            p.contact_id = (exc.details or {}).get("contact_id")
            linked += 1
        p.status = "promoted"
    c.status = "promoted"
    _audit(db, ctx, "prospect_company.promoted", "prospect_company", c.id, f"Added {c.name} to the CRM")
    return {"crm_company_id": c.crm_company_id, "contacts_added": added, "contacts_linked": linked}


# ------------------------------------------------------------------ do-not-contact

def _parse_exclusion(value: str) -> tuple[str, str]:
    v = value.strip().lower()
    if "@" in v:
        if not em.ascii_name(v.split("@")[0]) and not v.split("@")[0]:
            raise ValidationFailed("Enter an email address or a domain", code="INVALID_EXCLUSION")
        return "email", v
    d = domain_of(v)
    if not d:
        raise ValidationFailed("Enter an email address or a domain like acme.com", code="INVALID_EXCLUSION")
    return "domain", d


def add_exclusion(db: Session, ctx: AppContext, value: str, reason: str | None) -> ProspectExclusion:
    ctx.require(Perm.CRM_WRITE)
    kind, v = _parse_exclusion(value)
    row = db.scalar(select(ProspectExclusion).where(ProspectExclusion.application_id == ctx.application_id,
                                                    ProspectExclusion.kind == kind, ProspectExclusion.value == v))
    if row:
        return row
    row = ProspectExclusion(organization_id=ctx.organization_id, application_id=ctx.application_id, kind=kind,
                            value=v, reason=reason, created_at=utcnow())
    db.add(row)
    db.flush()
    if kind == "domain":
        for c in db.scalars(select(ProspectCompany).where(ProspectCompany.application_id == ctx.application_id,
                                                          or_(ProspectCompany.domain == v,
                                                              ProspectCompany.domain.like(f"%.{v}")))):
            c.status, c.fit_score = "excluded", 0
    else:
        for p in db.scalars(select(ProspectPerson).where(ProspectPerson.application_id == ctx.application_id,
                                                         ProspectPerson.email == v, ProspectPerson.status == "new")):
            p.status = "excluded"
    return row


def list_exclusions(db: Session, ctx: AppContext) -> list[dict]:
    ctx.require(Perm.CRM_READ)
    return [{"id": r.id, "kind": r.kind, "value": r.value, "reason": r.reason, "created_at": r.created_at}
            for r in db.scalars(select(ProspectExclusion).where(ProspectExclusion.application_id == ctx.application_id)
                                .order_by(ProspectExclusion.created_at.desc()))]


def delete_exclusion(db: Session, ctx: AppContext, exclusion_id: str) -> None:
    ctx.require(Perm.CRM_WRITE)
    r = db.get(ProspectExclusion, exclusion_id)
    if r is None or r.application_id != ctx.application_id:
        raise NotFound("Not found")
    db.delete(r)
