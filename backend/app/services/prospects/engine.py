"""The prospecting pipeline: run a search, research each company's website, find decision makers and their
email address, verify the best one, and score the company.

Runs from the API ("Run now", in a background task) and from the scheduler tick (scheduled searches and any
companies still waiting for research). Live runs are charged from the wallet per new company and per email
verification; simulated runs (PROSPECTS_LIVE off) are free and never touch the network.
"""
import json
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models import Application, OrganizationMember
from app.models.prospects import (
    ProspectCompany,
    ProspectEmailDomain,
    ProspectExclusion,
    ProspectPerson,
    ProspectRun,
    ProspectSearch,
    ProspectSignal,
)
from app.services.billing import plans
from app.services.billing import wallet as wl
from app.services.prospects import emails as em
from app.services.prospects import extract as ex
from app.services.prospects import simulated
from app.services.prospects.discovery import DiscoveryError, discover
from app.services.prospects.fetch import FetchError, fetch
from app.utils.time import utcnow

log = get_logger(__name__)
MAX_PEOPLE = 2  # decision makers kept per company


# ------------------------------------------------------------------ billing

def live() -> bool:
    return bool(settings.PROSPECTS_LIVE)


def price(db: Session, organization_id: str, kind: str, w=None) -> Decimal:
    w = w or wl.get_wallet(db, organization_id)
    row = settings.PROSPECT_PRICING[kind]
    base = row.get(w.currency) if w.currency in row else wl.convert(row["USD"], "USD", w.currency)
    return wl.dec(Decimal(str(base)) * plans.usage_multiplier(db, organization_id))


def _charge(db: Session, org_id: str, app_id: str, kind: str, key: str, ref_type: str, ref_id: str,
            description: str) -> bool:
    """Debit one unit. False (and nothing charged) when the wallet can't cover it. Free when simulated."""
    if not live():
        return True
    w = wl.get_wallet(db, org_id)
    amount = price(db, org_id, kind, w)
    if amount <= 0:
        return True
    if wl.available(db, w) < amount:
        return False
    wl.post(db, w, "usage", -amount, description=description[:255], idempotency_key=key, application_id=app_id,
            channel="prospects", reference_type=ref_type, reference_id=ref_id, meta={"units": 1, "kind": kind})
    return True


def _notify_no_credit(db: Session, search: ProspectSearch) -> None:
    from app.services.notification_service import notify

    for uid in db.scalars(select(OrganizationMember.user_id).where(
            OrganizationMember.organization_id == search.organization_id,
            OrganizationMember.role_key.in_(("owner", "admin")))):
        notify(db, uid, type_="prospects_wallet_empty", level="warning",
               title=f"Prospect search “{search.name}” stopped: wallet empty"[:160],
               body="Add credit to keep finding companies and verifying emails.",
               link=f"/orgs/{search.organization_id}/billing", organization_id=search.organization_id,
               application_id=search.application_id)


# ------------------------------------------------------------------ exclusions

def excluded(db: Session, app_id: str, domain: str | None = None, email: str | None = None) -> bool:
    rows = db.execute(select(ProspectExclusion.kind, ProspectExclusion.value).where(
        ProspectExclusion.application_id == app_id)).all()
    for kind, value in rows:
        if kind == "domain" and domain and (domain == value or domain.endswith("." + value)):
            return True
        if kind == "email" and email and email.lower() == value:
            return True
        if kind == "domain" and email:
            host = email.lower().split("@")[-1]
            if host == value or host.endswith("." + value):
                return True
    return False


# ------------------------------------------------------------------ searches

def next_run(schedule: str):
    return {"daily": utcnow() + timedelta(days=1), "weekly": utcnow() + timedelta(days=7)}.get(schedule)


def run_search(db: Session, search: ProspectSearch) -> ProspectRun:
    """Find new companies for a search (deduplicated against everything this app already has or excluded)."""
    run = ProspectRun(organization_id=search.organization_id, application_id=search.application_id,
                      search_id=search.id, source=search.source, status="running", simulated=not live())
    db.add(run)
    db.flush()
    known = set(db.scalars(select(ProspectCompany.domain).where(
        ProspectCompany.application_id == search.application_id)))
    try:
        batch = discover(search.criteria or {}, search.source, max(1, min(search.max_per_run, 200)), known)
    except DiscoveryError as exc:
        run.status, run.error, run.finished_at = "failed", str(exc)[:500], utcnow()
        search.last_run_at, search.next_run_at = utcnow(), next_run(search.schedule)
        return run
    run.source, run.queries, run.found, run.cost_usd = batch.source, batch.queries, len(batch.items), batch.cost_usd
    new = 0
    for f in batch.items:
        if excluded(db, search.application_id, domain=f.domain):
            continue
        c = ProspectCompany(organization_id=search.organization_id, application_id=search.application_id,
                            search_id=search.id, name=f.name, domain=f.domain, website=f.website, phone=f.phone,
                            address=(f.address or None) and f.address[:500], city=f.city, country=f.country,
                            category=(f.category or None) and f.category[:120], rating=f.rating, reviews=f.reviews,
                            source=batch.source, source_ref=f.source_ref, matched_keyword=f.keyword,
                            research_status="queued", tech=[])
        db.add(c)
        db.flush()
        if not _charge(db, search.organization_id, search.application_id, "company", f"prospect-company:{c.id}",
                       "prospect_company", c.id, f"Prospect found · {f.name}"):
            db.delete(c)
            run.status = "no_credit"
            _notify_no_credit(db, search)
            break
        new += 1
    run.new_companies = new
    if run.status == "running":
        run.status = "failed" if (batch.errors and not batch.items) else "done"
    if batch.errors:
        run.error = "; ".join(batch.errors)[:500]
    run.finished_at = utcnow()
    search.companies_found = (search.companies_found or 0) + new
    search.last_run_at, search.next_run_at = utcnow(), next_run(search.schedule)
    return run


# ------------------------------------------------------------------ research

def _get(url: str, *, json_: bool = False):
    """Fetch through the simulator for .example sites, the safe fetcher otherwise."""
    sim = simulated.page(url) if ".example" in url else None
    if sim:
        return ex.parse(*sim)
    if ".example" in url:
        raise FetchError("unreachable", "No such page")
    page = fetch(url, json=json_)
    return json.loads(page.text) if json_ else ex.parse(page.url, page.text)


def _ats(provider: str, slug: str):
    if slug.endswith("sim"):
        return simulated.ats(provider, slug)
    try:
        return _get(ex.ats_api_url(provider, slug), json_=True)
    except (FetchError, ValueError):
        return None


def _signal(c: ProspectCompany, code: str, label: str, value: str | None = None, confidence: float = 1.0,
            evidence: str | None = None) -> ProspectSignal:
    return ProspectSignal(organization_id=c.organization_id, application_id=c.application_id, company_id=c.id,
                          code=code, label=label[:200], value=(value or None) and value[:500], confidence=confidence,
                          evidence_url=(evidence or None) and evidence[:500])


def _domain_facts(db: Session, domain: str, published: list[str], names: list[tuple]) -> ProspectEmailDomain:
    row = db.get(ProspectEmailDomain, domain)
    learned = em.infer_pattern(published, names)
    if row is None or row.checked_at < utcnow() - timedelta(days=30):
        host = "other" if domain.endswith(".example") else em.mail_host(domain)
        if row is None:
            row = ProspectEmailDomain(domain=domain, mail_host=host)
            db.add(row)
        row.mail_host, row.checked_at = host, utcnow()
    if learned:
        row.pattern, row.pattern_source = learned, "published"
    elif not row.pattern:
        row.pattern, row.pattern_source = "first.last", "default"
    return row


def research(db: Session, c: ProspectCompany, criteria: dict | None = None) -> None:
    """Read the company's site: facts (signals), decision makers and their likely email address."""
    criteria = criteria or {}
    base = c.website or f"https://{c.domain}/"
    try:
        home = _get(base)
    except FetchError as exc:
        c.research_status = "challenged" if exc.kind == "challenged" else "unreachable"
        c.research_error, c.researched_at = str(exc)[:300], utcnow()
        c.fit_score = score(db, c)
        return
    db.execute(delete(ProspectSignal).where(ProspectSignal.company_id == c.id))
    signals: list[ProspectSignal] = []
    c.description = (home.description or (home.title or None) or c.description)
    tech = []
    for code, label, kind in ex.fingerprints(home):
        tech.append(label)
        signals.append(_signal(c, kind if kind != "tech" else "tech", label, code, 0.9, home.url))
    c.tech = tech
    published = ex.emails(home, c.domain)

    # Hiring: public job boards (high confidence) or a careers page (lower).
    roles: list[str] = []
    for provider, slug in ex.job_boards(home):
        data = _ats(provider, slug)
        roles += ex.ats_jobs(provider, data) if data else []
        if roles:
            signals.append(_signal(c, "hiring", f"Hiring: {len(roles)} open role{'s' if len(roles) != 1 else ''}",
                                   ", ".join(roles[:5]), 0.95, f"https://{ex.ats_api_url(provider, slug).split('/')[2]}"))
            break
    wanted = [w.lower() for w in criteria.get("hiring") or [] if w]
    if wanted and roles:
        hits = [r for r in roles if any(w in r.lower() for w in wanted)]
        if hits:
            signals.append(_signal(c, "hiring_match", f"Hiring for {hits[0]}", ", ".join(hits[:5]), 0.95))
    if not roles and (cl := ex.careers_link(home, c.domain)):
        signals.append(_signal(c, "careers_page", "Has a careers page", None, 0.6, cl))

    # People: team/about pages, then the home page.
    found: list[ex.Person] = []
    for url in ex.team_links(home, c.domain):
        try:
            doc = _get(url)
        except FetchError:
            continue
        found += [p for p in ex.people(doc, c.name) if p.full_name.lower() not in {f.full_name.lower() for f in found}]
        published += [e for e in ex.emails(doc, c.domain) if e not in published]
    found += [p for p in ex.people(home, c.name) if p.full_name.lower() not in {f.full_name.lower() for f in found}]
    titles = [t.lower() for t in criteria.get("titles") or [] if t]
    order = {"owner": 0, "exec": 1, "manager": 2, "other": 3}
    found.sort(key=lambda p: (0 if titles and p.title and any(t in p.title.lower() for t in titles) else 1,
                              order[p.seniority]))
    names = [ex.split_name(p.full_name) for p in found]
    facts = _domain_facts(db, c.domain, published, names)
    if facts.mail_host == "none":
        signals.append(_signal(c, "no_mail", "Domain can't receive email", None, 0.9))

    # Keep what was promoted or excluded; rebuild the rest.
    keep = {p.full_name.lower() if p.full_name else (p.email or ""): p for p in db.scalars(
        select(ProspectPerson).where(ProspectPerson.company_id == c.id))}
    for key, p in list(keep.items()):
        if p.status == "new":
            db.delete(p)
            keep.pop(key)
    added = 0
    for p, (first, last) in zip(found, names, strict=False):
        if added >= MAX_PEOPLE:
            break
        if p.full_name.lower() in keep:
            added += 1
            continue
        email, source = None, None
        mine = [e for e in published if any(em.local_for(pat, first, last) == e.split("@")[0] for pat in em.PATTERNS)]
        if mine:
            email, source = mine[0], "published"
        elif facts.mail_host != "none" and facts.pattern:
            local = em.local_for(facts.pattern, first, last)
            others = [em.local_for(facts.pattern, *n) for n in names if n != (first, last)]
            if local and local not in others:
                email, source = f"{local}@{c.domain}", "pattern"
        if email and excluded(db, c.application_id, email=email):
            email, source = None, None
        db.add(ProspectPerson(organization_id=c.organization_id, application_id=c.application_id, company_id=c.id,
                              full_name=p.full_name[:160], first_name=first, last_name=last,
                              title=(p.title or None) and p.title[:160], seniority=p.seniority, email=email,
                              email_source=source, email_status="guess" if email else "none",
                              source_url=p.source_url[:500]))
        added += 1
    if added == 0 and facts.mail_host != "none":
        inbox = next((e for e in published if e.split("@")[0] in ex.GENERIC_LOCALS), None)
        if inbox and not excluded(db, c.application_id, email=inbox) and inbox not in keep:
            db.add(ProspectPerson(organization_id=c.organization_id, application_id=c.application_id,
                                  company_id=c.id, full_name=None, title="General inbox", seniority="inbox",
                                  email=inbox, email_source="published", email_status="guess", source_url=home.url))
    for s in signals:
        db.add(s)
    c.research_status, c.research_error, c.researched_at = "done", None, utcnow()
    db.flush()
    c.fit_score = score(db, c)


def verify_person(db: Session, p: ProspectPerson) -> str:
    """Check one address (charged once per address). Returns the new status."""
    from app.core.errors import ValidationFailed

    if not p.email:
        raise ValidationFailed("This person has no email address to verify", code="NO_EMAIL")
    if p.email_status in ("verified", "invalid", "risky") and p.verifier:
        return p.email_status
    host = (db.get(ProspectEmailDomain, p.email.split("@")[-1]) or ProspectEmailDomain(mail_host="other")).mail_host
    if not live():
        verdict = em.simulated_verdict(p.email)
    else:
        if not em.verifiers_configured():
            raise ValidationFailed("Email verification isn't connected on this platform yet",
                                   code="VERIFIER_NOT_CONFIGURED")
        w = wl.get_wallet(db, p.organization_id)
        if wl.available(db, w) < price(db, p.organization_id, "verification", w):
            raise ValidationFailed("Your wallet doesn't have enough credit to verify this address",
                                   code="INSUFFICIENT_FUNDS")
        try:
            verdict = em.verify(p.email, host)
        except em.VerifierUnavailable as exc:
            raise ValidationFailed(str(exc), code="VERIFIER_UNAVAILABLE") from exc
        _charge(db, p.organization_id, p.application_id, "verification", f"prospect-verify:{p.id}:{p.email}",
                "prospect_person", p.id, f"Email verification · {p.email}")
    p.email_status = {"unknown": "risky"}.get(verdict.status, verdict.status)
    p.verifier, p.verified_at = verdict.provider, utcnow()
    c = db.get(ProspectCompany, p.company_id)
    if c:
        db.flush()
        c.fit_score = score(db, c)
    return p.email_status


def auto_verify(db: Session, c: ProspectCompany) -> None:
    """Verify the best person's address (one check per company) when the search asks for it."""
    best = db.scalars(select(ProspectPerson).where(
        ProspectPerson.company_id == c.id, ProspectPerson.email.is_not(None), ProspectPerson.email_status == "guess",
        ProspectPerson.status == "new").order_by(ProspectPerson.created_at)).first()
    if not best:
        return
    try:
        verify_person(db, best)
    except Exception as exc:  # noqa: BLE001 - no verifier / no credit: leave it as a guess
        log.info("prospect_auto_verify_skipped", reason=getattr(exc, "code", type(exc).__name__))


# ------------------------------------------------------------------ scoring

def score(db: Session, c: ProspectCompany) -> int:
    """0-100: matches the profile (20), decision maker found (30/15/5), reachable email (25/12/5), hiring (25)."""
    if c.status == "excluded":
        return 0
    pts = 20 if c.matched_keyword else 10
    ppl = db.scalars(select(ProspectPerson).where(ProspectPerson.company_id == c.id)).all()
    sen = {p.seniority for p in ppl}
    pts += 30 if sen & {"owner", "exec"} else 15 if sen & {"manager", "other"} else 5 if "inbox" in sen else 0
    st = {p.email_status for p in ppl}
    pts += 25 if "verified" in st else 12 if "risky" in st else 5 if "guess" in st else 0
    codes = set(db.scalars(select(ProspectSignal.code).where(ProspectSignal.company_id == c.id)))
    pts += 25 if "hiring_match" in codes else 15 if "hiring" in codes else 5 if "careers_page" in codes else 0
    return min(100, pts)


# ------------------------------------------------------------------ orchestration

def research_queued(db: Session, *, application_id: str | None = None, limit: int | None = None,
                    ids: list[str] | None = None) -> int:
    q = select(ProspectCompany).where(ProspectCompany.research_status == "queued",
                                      ProspectCompany.status != "excluded")
    if application_id:
        q = q.where(ProspectCompany.application_id == application_id)
    if ids is not None:
        q = q.where(ProspectCompany.id.in_(ids or [""]))
    done = 0
    for c in db.scalars(q.order_by(ProspectCompany.created_at).limit(limit or settings.PROSPECT_RESEARCH_BATCH)):
        search = db.get(ProspectSearch, c.search_id) if c.search_id else None
        try:
            research(db, c, (search.criteria if search else None))
            if search and search.auto_verify and c.research_status == "done":
                auto_verify(db, c)
        except Exception as exc:  # noqa: BLE001 - one bad site must not stop the queue
            log.exception("prospect_research_failed", company_id=c.id)
            c.research_status, c.research_error = "failed", type(exc).__name__
        db.commit()
        done += 1
    return done


def run_now(search_id: str) -> None:
    """Background task for "Run now": find companies, then research them."""
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        s = db.get(ProspectSearch, search_id)
        if s is None:
            return
        run = run_search(db, s)
        db.commit()
        if run.new_companies:
            ids = list(db.scalars(select(ProspectCompany.id).where(
                ProspectCompany.search_id == s.id, ProspectCompany.research_status == "queued")))
            research_queued(db, ids=ids, limit=len(ids))


def tick() -> dict:
    """Scheduler: due searches, then a batch of companies still waiting for research."""
    from app.core.database import SessionLocal

    out = {"searches": 0, "researched": 0}
    with SessionLocal() as db:
        due = db.scalars(select(ProspectSearch).where(
            ProspectSearch.status == "active", ProspectSearch.schedule != "manual",
            ProspectSearch.next_run_at.is_not(None), ProspectSearch.next_run_at <= utcnow()).limit(5)).all()
        for s in due:
            if db.get(Application, s.application_id) is None:
                continue
            run_search(db, s)
            db.commit()
            out["searches"] += 1
        out["researched"] = research_queued(db)
    return out


def counts(db: Session, app_id: str) -> dict:
    """The prospecting funnel for an application."""
    base = select(func.count()).select_from(ProspectCompany).where(ProspectCompany.application_id == app_id,
                                                                     ProspectCompany.status != "excluded")
    people = select(func.count()).select_from(ProspectPerson).where(ProspectPerson.application_id == app_id,
                                                                    ProspectPerson.status != "excluded")
    return {
        "companies": db.scalar(base) or 0,
        "researched": db.scalar(base.where(ProspectCompany.research_status == "done")) or 0,
        "queued": db.scalar(base.where(ProspectCompany.research_status == "queued")) or 0,
        "decision_makers": db.scalar(people.where(ProspectPerson.seniority != "inbox")) or 0,
        "verified_emails": db.scalar(people.where(ProspectPerson.email_status == "verified")) or 0,
        "promoted": db.scalar(base.where(ProspectCompany.status == "promoted")) or 0,
    }
