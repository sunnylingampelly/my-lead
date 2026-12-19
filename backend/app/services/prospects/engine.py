"""The prospecting pipeline: discover companies from open data, identify and politely crawl their public websites,
extract business contact facts with provenance, check emails for free, and score each company.

Runs as Celery tasks on the "prospects" queue (app.tasks.prospects): a search run (discovery), then one research task
per company (crawling). The scheduler tick runs due searches and hands queued companies to research tasks. Live runs
are charged from the wallet per new company (PROSPECT_PRICING["company"]); every data source and every email check is
free. Sample runs (PROSPECTS_LIVE off) are free, never touch the network and are labelled as sample data.

Never invented in live mode: a value is either found (with its source URL, method and time) or shown as "Not Found".
The only inferred values are email pattern guesses, always labelled "pattern_guess".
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
    ProspectFact,
    ProspectPerson,
    ProspectRun,
    ProspectSearch,
    ProspectSignal,
)
from app.services.billing import plans
from app.services.billing import wallet as wl
from app.services.prospects import crawl as cr
from app.services.prospects import emails as em
from app.services.prospects import extract as ex
from app.services.prospects import scoring, simulated
from app.services.prospects.discovery import DiscoveryError, discover
from app.services.prospects.fetch import FetchError, Page, fetch
from app.services.prospects.found import Found, name_key
from app.utils.time import utcnow

log = get_logger(__name__)
MAX_PEOPLE = 3  # decision makers kept per company
STALE_CRAWL = timedelta(minutes=30)
GOOD_STATUSES = ("valid_domain", "verified")


# ------------------------------------------------------------------ billing

def live() -> bool:
    return bool(settings.PROSPECTS_LIVE)


def price(db: Session, organization_id: str, kind: str, w=None) -> Decimal:
    row = settings.PROSPECT_PRICING.get(kind)
    if not row:
        return Decimal("0")
    w = w or wl.get_wallet(db, organization_id)
    base = row.get(w.currency) if w.currency in row else wl.convert(row["USD"], "USD", w.currency)
    return wl.dec(Decimal(str(base)) * plans.usage_multiplier(db, organization_id))


def _charge(db: Session, org_id: str, app_id: str, kind: str, key: str, ref_type: str, ref_id: str,
            description: str) -> bool:
    """Debit one unit. False (and nothing charged) when the wallet can't cover it. Free for sample data."""
    if not live():
        return True
    w = wl.get_wallet(db, org_id)
    amount = price(db, org_id, kind, w)
    if amount <= 0:
        return True
    if wl.available(db, w, app_id) < amount:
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
               body="Add credit to keep finding companies.",
               link=f"/orgs/{search.organization_id}/billing", organization_id=search.organization_id,
               application_id=search.application_id)


# ------------------------------------------------------------------ exclusions (do-not-contact / opt-out)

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


# ------------------------------------------------------------------ searches (discovery)

def next_run(schedule: str):
    return {"daily": utcnow() + timedelta(days=1), "weekly": utcnow() + timedelta(days=7)}.get(schedule)


def _fact(c: ProspectCompany, kind: str, value: str, source: str, url: str | None, method: str | None, *,
          label: str | None = None, status: str | None = None, detail: dict | None = None) -> ProspectFact:
    return ProspectFact(organization_id=c.organization_id, application_id=c.application_id, company_id=c.id,
                        kind=kind, value=value[:500], label=(label or None) and label[:160], status=status,
                        detail=detail, source=source[:20], source_url=(url or None) and url[:500],
                        method=(method or None) and method[:24], found_at=utcnow())


def _company_from(f: Found, search: ProspectSearch) -> ProspectCompany:
    e164, valid, ptype = ex.normalize_phone(f.phone, f.country) if f.phone else (None, False, None)
    return ProspectCompany(
        organization_id=search.organization_id, application_id=search.application_id, search_id=search.id,
        name=f.name[:200], domain=f.domain, dedupe_key=f.dedupe_key, website=(f.website or None) and f.website[:500],
        phone=e164 or ((f.phone or None) and f.phone[:40]), phone_valid=valid if f.phone else None, phone_type=ptype,
        address=(f.address or None) and f.address[:500], city=(f.city or None) and f.city[:100], country=f.country,
        category=(f.category or None) and f.category[:120], industry=f.industry, employees=f.employees,
        latitude=f.lat, longitude=f.lon, rating=f.rating, reviews=f.reviews, source=f.source,
        source_ref=(f.source_ref or None) and f.source_ref[:120], sources=f.sources, field_sources=f.field_sources,
        matched_keyword=(f.keyword or None) and f.keyword[:120], research_status="queued", tech=[])


RUN_STALE = timedelta(minutes=20)  # a "running" run older than this died with its worker


def start_run(db: Session, search: ProspectSearch) -> ProspectRun | None:
    """Claim the search and record a running run, or None when another run of it is still in progress.

    Commits, so no lock is held while discovery waits on the network: the run row's foreign key keeps a shared lock
    on the search row until commit, and holding it through a minute of Overpass calls made every other writer of
    the search (a second click on Run, the scheduler) fail with "Lock wait timeout exceeded"."""
    db.scalar(select(ProspectSearch.id).where(ProspectSearch.id == search.id).with_for_update())
    busy = db.scalar(select(ProspectRun.id).where(ProspectRun.search_id == search.id, ProspectRun.status == "running",
                                                  ProspectRun.started_at > utcnow() - RUN_STALE).limit(1))
    if busy:
        db.rollback()
        return None
    run = ProspectRun(organization_id=search.organization_id, application_id=search.application_id,
                      search_id=search.id, source=search.source, status="running", simulated=not live())
    db.add(run)
    db.commit()
    return run


def month_room(db: Session, organization_id: str) -> int | None:
    """How many more new prospect companies the plan allows this calendar month (UTC); None = unlimited."""
    from app.services.billing import plans

    cap = plans.limit(db, organization_id, "prospects_per_month")
    if cap is None:
        return None
    start = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = db.scalar(select(func.count(ProspectCompany.id)).where(
        ProspectCompany.organization_id == organization_id, ProspectCompany.created_at >= start)) or 0
    return max(cap - used, 0)


def run_search(db: Session, search: ProspectSearch, run: ProspectRun | None = None) -> ProspectRun:
    """Find new companies for a search (deduplicated against everything this app already has or excluded)."""
    if run is None:
        run = ProspectRun(organization_id=search.organization_id, application_id=search.application_id,
                          search_id=search.id, source=search.source, status="running", simulated=not live())
        db.add(run)
        db.flush()
    known: set[str] = set()
    for dom, key in db.execute(select(ProspectCompany.domain, ProspectCompany.dedupe_key).where(
            ProspectCompany.application_id == search.application_id)):
        known.update(x for x in (dom, key) if x)
    room = month_room(db, search.organization_id)
    if room is not None and room <= 0:
        run.status, run.finished_at = "plan_limit", utcnow()
        run.error = ("Your Starter plan includes 100 new prospects a month and they are used up. Upgrade to Pro for "
                     "unlimited prospects.")
        search.last_run_at, search.next_run_at = utcnow(), next_run(search.schedule)
        return run
    want = max(1, min(search.max_per_run, 200))
    if room is not None:
        want = min(want, room)
    try:
        batch = discover(search.criteria or {}, search.source, want, known, db=db)
    except DiscoveryError as exc:
        run.status, run.error, run.finished_at = "failed", str(exc)[:500], utcnow()
        search.last_run_at, search.next_run_at = utcnow(), next_run(search.schedule)
        return run
    run.source, run.queries, run.found, run.cost_usd = batch.source, batch.queries, len(batch.items), 0
    run.stats = batch.stats
    new = 0
    for f in batch.items:
        if excluded(db, search.application_id, domain=f.domain) or \
                (f.email and excluded(db, search.application_id, email=f.email)):
            continue
        c = _company_from(f, search)
        db.add(c)
        db.flush()
        if not _charge(db, search.organization_id, search.application_id, "company", f"prospect-company:{c.id}",
                       "prospect_company", c.id, f"Prospect found · {f.name}"):
            db.delete(c)
            run.status = "no_credit"
            _notify_no_credit(db, search)
            break
        if c.phone:
            src = f.field_sources.get("phone") or {}
            db.add(_fact(c, "phone", c.phone, src.get("source", f.source), src.get("url"), "source_record",
                         label=c.phone_type, status="valid" if c.phone_valid else "invalid"))
        if f.email:
            src = f.field_sources.get("email") or {}
            db.add(_fact(c, "email", f.email, src.get("source", f.source), src.get("url"), "source_record",
                         status="unchecked"))
        for kind, url in f.socials.items():
            db.add(_fact(c, "social", url, f.source, f.source_url, "source_record", label=kind))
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


# ------------------------------------------------------------------ fetching (real or sample sites)

def _sample_get(url: str, **_kw) -> Page:
    """Sample websites (*.example) when PROSPECTS_LIVE is off: no network."""
    if url.endswith("/robots.txt"):
        return Page(url, 200, "User-agent: *\nAllow: /\n", "text/plain")
    sim = simulated.page(url)
    if not sim:
        raise FetchError("http", "No such page", 404)
    return Page(sim[0], 200, sim[1], "text/html")


def _getter(c: ProspectCompany):
    return _sample_get if c.source == "simulated" or (c.domain or "").endswith(".example") else fetch


def _ats(provider: str, slug: str) -> list[str]:
    """Open roles from a public job-board API the company's site links to (robots.txt respected)."""
    if slug.endswith("sim"):
        data = simulated.ats(provider, slug)
        return ex.ats_jobs(provider, data) if data else []
    url = ex.ats_api_url(provider, slug)
    try:
        rob = cr.robots_for(cr.origin(url))
        if not rob.allowed(url):
            return []
        page = fetch(url, json=True, allow=rob.allowed)
        return ex.ats_jobs(provider, json.loads(page.text))
    except (FetchError, ValueError):
        return []


# ------------------------------------------------------------------ website identification

_TLDS = {"IN": ("com", "in", "co.in"), "AE": ("ae", "com"), "US": ("com",)}


def guess_website(c: ProspectCompany) -> tuple[str, str] | None:
    """A website for a business no source gave one for: only a domain that resolves AND whose homepage names the
    business (or shows its phone/address). Returns (url, how) or None. Never a blind guess."""
    words = name_key(c.name).split()
    if not words or not live():
        return None
    stems = list(dict.fromkeys(["".join(words), "-".join(words)]))
    for stem in stems[:2]:
        if len(stem) < 4:
            continue
        for tld in _TLDS.get((c.country or "IN").upper(), ("com",)):
            dom = f"{stem}.{tld}"
            if not (em._resolve(dom, "A") or em._resolve(dom, "AAAA")):
                continue
            site = cr.crawl_site(f"https://{dom}/", max_pages=1)
            if site.status != "done" or not site.docs:
                continue
            how = ex.mentions_company(site.docs[0][1], c.name, phone=c.phone if c.phone_valid else None,
                                      address=c.address)
            if how:
                return site.docs[0][1].url, how
    return None


# ------------------------------------------------------------------ research (crawling + extraction)

def _signal(c: ProspectCompany, code: str, label: str, value: str | None = None, confidence: float = 1.0,
            evidence: str | None = None) -> ProspectSignal:
    return ProspectSignal(organization_id=c.organization_id, application_id=c.application_id, company_id=c.id,
                          code=code, label=label[:200], value=(value or None) and value[:500], confidence=confidence,
                          evidence_url=(evidence or None) and evidence[:500])


def _pattern(db: Session, domain: str, published: list[str], names: list[tuple]) -> str | None:
    """The company's address pattern, learnt from published addresses (cached per domain). None when unknown:
    no default pattern is assumed."""
    row = db.get(ProspectEmailDomain, domain)
    learned = em.infer_pattern(published, names)
    if learned:
        row = row or em.domain_row(db, domain)
        row.pattern, row.pattern_source = learned, "published"
        return learned
    return row.pattern if row is not None and row.pattern_source == "published" else None


def _set_field(c: ProspectCompany, name: str, value, source: str, url: str | None, method: str) -> None:
    setattr(c, name, value)
    fs = dict(c.field_sources or {})
    fs[name] = {"source": source, "url": url, "method": method, "at": utcnow().isoformat()}
    c.field_sources = fs


def _criteria(db: Session, c: ProspectCompany) -> tuple[dict, bool]:
    search = db.get(ProspectSearch, c.search_id) if c.search_id else None
    return (search.criteria if search else {}) or {}, (search.auto_verify if search else True)


def research(db: Session, c: ProspectCompany, criteria: dict | None = None, check_emails: bool = True) -> None:
    """Identify the website if needed, crawl it politely, extract facts with provenance, check emails, score."""
    criteria = criteria or {}
    if not c.domain:
        got = guess_website(c)
        if got:
            url, how = got
            dom = ex.domain_of(url)
            clash = db.scalar(select(ProspectCompany.id).where(ProspectCompany.application_id == c.application_id,
                                                               ProspectCompany.domain == dom,
                                                               ProspectCompany.id != c.id))
            if not clash:
                c.domain = dom
                _set_field(c, "website", url, "website_guess", url, f"homepage_names_{how}"[:24])
                if excluded(db, c.application_id, domain=dom):
                    c.status = "excluded"
        if not c.domain:
            c.research_status, c.research_error, c.researched_at = "no_website", "No website found", utcnow()
            c.crawl_pages, c.crawl_log = 0, []
            _rescore(db, c, criteria)
            return
    if c.status == "excluded":
        c.research_status = "done"
        _rescore(db, c, criteria)
        return
    try:
        get = _getter(c)
        site = cr.crawl_site(c.website or f"https://{c.domain}/", get=get, polite=get is fetch)
    except cr.DomainBusy:
        c.research_status = "queued"  # another worker is on this website: a later tick tries again
        return
    c.crawl_pages, c.crawl_log, c.researched_at = site.pages, site.log_dicts(), utcnow()
    if site.status != "done":
        c.research_status = site.status
        c.research_error = (site.error or None) and site.error[:300]
        _rescore(db, c, criteria)
        return
    _extract_all(db, c, site, criteria, check_emails)
    c.research_status, c.research_error = "done", (site.error or None) and site.error[:300]
    db.flush()
    _rescore(db, c, criteria)


def _extract_all(db: Session, c: ProspectCompany, site: cr.SiteCrawl, criteria: dict, check_emails: bool) -> None:
    domain = site.domain or c.domain
    region = (c.country or "IN").upper()
    home = site.docs[0][1]
    db.execute(delete(ProspectSignal).where(ProspectSignal.company_id == c.id))
    db.execute(delete(ProspectFact).where(ProspectFact.company_id == c.id,
                                          ProspectFact.source.not_in(("osm", "wikidata", "overture"))))
    signals: list[ProspectSignal] = []
    facts: list[ProspectFact] = []

    org = ex.organization(home)
    if org.get("description"):
        _set_field(c, "description", org["description"][:2000], "website", home.url, "meta_or_jsonld")
    if org.get("logo"):
        _set_field(c, "logo_url", org["logo"][:500], "website", home.url, "jsonld_or_img")
    if org.get("employees") and not c.employees:
        _set_field(c, "employees", org["employees"], "website", home.url, "jsonld")
    tech = []
    for code, label, kind in ex.fingerprints(home):
        tech.append(label)
        signals.append(_signal(c, kind, label, code, 0.9, home.url))
    c.tech = tech

    published: list[tuple[str, str, str]] = []  # (email, method, page url)
    phones: dict[str, tuple[str, str, str]] = {}
    socials: dict[str, tuple[str, str]] = {}
    found: list[ex.Person] = []
    jobs: list[tuple[ex.Job, str]] = []
    careers: str | None = None
    hiring_line: tuple[str, str] | None = None
    for kind, doc in site.docs:
        for e, method in ex.email_hits(doc, domain, allow_free=True):
            if e not in {p[0] for p in published}:
                published.append((e, method, doc.url))
        for e164, ptype, method in ex.phone_hits(doc, region):
            phones.setdefault(e164, (ptype, method, doc.url))
        for k, url in ex.socials(doc).items():
            socials.setdefault(k, (url, doc.url))
        if kind in ("home", "team", "about", "contact"):
            names = {p.full_name.lower() for p in found}
            found += [p for p in ex.people(doc, c.name) if p.full_name.lower() not in names]
        jobs += [(j, doc.url) for j in ex.job_postings(doc)]
        if kind == "careers" and not careers:
            careers = doc.url
        careers = careers or ex.careers_link(doc, domain)
        if not hiring_line and (h := ex.hiring_text(doc)):
            hiring_line = (h, doc.url)

    # Emails published on the site, with free checks.
    for e, method, url in published:
        if excluded(db, c.application_id, email=e):
            continue
        chk = em.check(e, db=db) if check_emails else None
        facts.append(_fact(c, "email", e, "website", url, method, status=chk.status if chk else "unchecked",
                           label="free_mail" if e.split("@")[1] in ex.FREE_MAIL else
                           ("role" if chk and chk.role else None), detail=chk.as_dict() if chk else None))
    for e164, (ptype, method, url) in phones.items():
        facts.append(_fact(c, "phone", e164, "website", url, method, label=ptype, status="valid"))
    if not c.phone_valid and phones:
        e164, (ptype, method, url) = next(iter(phones.items()))
        _set_field(c, "phone", e164, "website", url, method)
        c.phone_valid, c.phone_type = True, ptype
    for k, (url, page) in socials.items():
        facts.append(_fact(c, "social", url, "website", page, "link", label=k))

    # Hiring: schema.org JobPosting, public job boards, a careers page, "we're hiring".
    roles = [j.title for j, _ in jobs]
    for j, url in jobs:
        facts.append(_fact(c, "job", j.title, "website", url, "jsonld_jobposting", label=j.location,
                           detail={"date_posted": j.date_posted, "url": j.url, "employment_type": j.employment_type}))
    if not roles:
        for doc in (d for _, d in site.docs):
            for provider, slug in ex.job_boards(doc):
                got = _ats(provider, slug)
                for t in got:
                    facts.append(_fact(c, "job", t, provider, ex.ats_api_url(provider, slug), "job_board_api"))
                roles += got
                if roles:
                    break
            if roles:
                break
    if roles:
        signals.append(_signal(c, "hiring", f"Hiring: {len(roles)} open role{'s' if len(roles) != 1 else ''}",
                               ", ".join(roles[:5]), 0.95, jobs[0][1] if jobs else careers))
        wanted = [w.lower() for w in criteria.get("hiring") or [] if w]
        hits = [r for r in roles if any(w in r.lower() for w in wanted)]
        if hits:
            signals.append(_signal(c, "hiring_match", f"Hiring for {hits[0]}", ", ".join(hits[:5]), 0.95))
    if careers:
        facts.append(_fact(c, "careers", careers, "website", careers, "link"))
        if not roles:
            signals.append(_signal(c, "careers_page", "Has a careers page", None, 0.6, careers))
    if hiring_line and not roles:
        signals.append(_signal(c, "hiring_text", "Says it is hiring", hiring_line[0], 0.6, hiring_line[1]))

    # People: decision makers in a professional context only; their published address, else a labelled guess.
    titles = [t.lower() for t in criteria.get("titles") or [] if t]
    order = {"owner": 0, "exec": 1, "manager": 2, "other": 3}
    found.sort(key=lambda p: (0 if titles and p.title and any(t in p.title.lower() for t in titles) else 1,
                              order[p.seniority]))
    names = [ex.split_name(p.full_name) for p in found]
    own = [e for e, _, _ in published if e.split("@")[1] == domain or e.split("@")[1].endswith("." + domain)]
    pattern = _pattern(db, domain, own, names)
    keep = {p.full_name.lower() if p.full_name else (p.email or ""): p for p in db.scalars(
        select(ProspectPerson).where(ProspectPerson.company_id == c.id))}
    for key, p in list(keep.items()):
        if p.status == "new":
            db.delete(p)
            keep.pop(key)
    by_email = {e: (m, u) for e, m, u in published}
    added = 0
    for p, (first, last) in zip(found, names, strict=False):
        if added >= MAX_PEOPLE:
            break
        if p.full_name.lower() in keep:
            added += 1
            continue
        email, source, src_url, guess = None, None, None, False
        mine = [e for e in own if any(em.local_for(pat, first, last) == e.split("@")[0] for pat in em.PATTERNS)]
        if mine:
            email, source, src_url = mine[0], "published", by_email[mine[0]][1]
        elif pattern:
            local = em.local_for(pattern, first, last)
            others = [em.local_for(pattern, *n) for n in names if n != (first, last)]
            if local and local not in others:
                email, source, guess = f"{local}@{domain}", "pattern", True
        if email and excluded(db, c.application_id, email=email):
            email, source, src_url, guess = None, None, None, False
        chk = em.check(email, guess=guess, db=db) if email and check_emails else None
        status = chk.status if chk else ("pattern_guess" if guess else "unchecked" if email else "none")
        db.add(ProspectPerson(organization_id=c.organization_id, application_id=c.application_id, company_id=c.id,
                              full_name=p.full_name[:160], first_name=first, last_name=last,
                              title=(p.title or None) and p.title[:160], seniority=p.seniority, email=email,
                              email_source=source, email_source_url=src_url, email_status=status,
                              email_checks=chk.as_dict() if chk else None, verifier="dns" if chk else None,
                              verified_at=utcnow() if chk else None, source_url=p.source_url[:500], method=p.method,
                              linkedin_url=(p.linkedin or None) and p.linkedin[:500]))
        if guess and email:
            facts.append(_fact(c, "email", email, "pattern", None, f"pattern:{pattern}", label=p.full_name,
                               status=status, detail=chk.as_dict() if chk else None))
        added += 1
    if added == 0:
        pool = own + [e for e, _, _ in published if e not in own]
        inbox = next((e for e in pool if e.split("@")[0] in ex.GENERIC_LOCALS), None) or next(iter(pool), None)
        if inbox and not excluded(db, c.application_id, email=inbox) and inbox not in keep:
            chk = em.check(inbox, db=db) if check_emails else None
            db.add(ProspectPerson(organization_id=c.organization_id, application_id=c.application_id,
                                  company_id=c.id, full_name=None, title="General inbox", seniority="inbox",
                                  email=inbox, email_source="published", email_source_url=by_email[inbox][1],
                                  email_status=chk.status if chk else "unchecked",
                                  email_checks=chk.as_dict() if chk else None, verifier="dns" if chk else None,
                                  verified_at=utcnow() if chk else None, source_url=by_email[inbox][1],
                                  method=by_email[inbox][0]))
    if own and check_emails and not em.lookup(domain).receives_mail:
        signals.append(_signal(c, "no_mail", "Domain can't receive email", None, 0.9))
    for x in signals + facts:
        db.add(x)


def check_person(db: Session, p: ProspectPerson) -> str:
    """Free email check (syntax, disposable, MX). Returns the new status."""
    from app.core.errors import ValidationFailed

    if not p.email:
        raise ValidationFailed("This person has no email address to check", code="NO_EMAIL")
    chk = em.check(p.email, guess=p.email_source == "pattern", db=db)
    p.email_status, p.email_checks = chk.status, chk.as_dict()
    p.verifier, p.verified_at = "dns", utcnow()
    c = db.get(ProspectCompany, p.company_id)
    if c:
        db.flush()
        _rescore(db, c, _criteria(db, c)[0])
    return p.email_status


verify_person = check_person  # the API's /verify endpoint


# ------------------------------------------------------------------ scoring

def _rescore(db: Session, c: ProspectCompany, criteria: dict | None = None) -> None:
    if c.status == "excluded":
        c.fit_score, c.score_breakdown = 0, []
        return
    db.flush()
    ppl = db.scalars(select(ProspectPerson).where(ProspectPerson.company_id == c.id)).all()
    codes = set(db.scalars(select(ProspectSignal.code).where(ProspectSignal.company_id == c.id)))
    rows = scoring.breakdown(c, list(ppl), codes, criteria)
    c.score_breakdown, c.fit_score = rows, scoring.total(rows)


def score(db: Session, c: ProspectCompany) -> int:
    _rescore(db, c, _criteria(db, c)[0])
    return c.fit_score


# ------------------------------------------------------------------ orchestration

def research_one(db: Session, c: ProspectCompany) -> None:
    cid = c.id
    criteria, auto = _criteria(db, c)
    c.research_status = "crawling"
    db.commit()
    try:
        research(db, c, criteria, check_emails=auto)
        db.commit()
    except Exception as exc:  # noqa: BLE001 - one bad site must not stop the queue
        db.rollback()
        log.exception("prospect_research_failed", company_id=cid)
        c = db.get(ProspectCompany, cid)
        if c is not None:
            c.research_status, c.research_error = "failed", type(exc).__name__
            db.commit()


def research_queued(db: Session, *, application_id: str | None = None, limit: int | None = None,
                    ids: list[str] | None = None) -> int:
    """Hand queued companies to research tasks (run inline when Celery is eager)."""
    from app.tasks.prospects import research_company

    for c in db.scalars(select(ProspectCompany).where(ProspectCompany.research_status == "crawling",
                                                      ProspectCompany.updated_at < utcnow() - STALE_CRAWL)):
        c.research_status = "queued"  # its worker died: back to the queue
    db.commit()
    q = select(ProspectCompany.id).where(ProspectCompany.research_status == "queued",
                                         ProspectCompany.status != "excluded")
    if application_id:
        q = q.where(ProspectCompany.application_id == application_id)
    if ids is not None:
        q = q.where(ProspectCompany.id.in_(ids or [""]))
    todo = list(db.scalars(q.order_by(ProspectCompany.created_at).limit(limit or settings.PROSPECT_RESEARCH_BATCH)))
    for cid in todo:
        if not settings.CELERY_TASK_ALWAYS_EAGER:
            db.execute(ProspectCompany.__table__.update().where(ProspectCompany.id == cid)
                       .values(research_status="crawling", updated_at=utcnow()))
            db.commit()
        research_company.delay(cid)
    return len(todo)


def run_now(search_id: str) -> None:
    """Celery task body: find companies, then hand them to research."""
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        s = db.get(ProspectSearch, search_id)
        if s is None:
            return
        claimed = start_run(db, s)
        if claimed is None:
            log.info("prospect_search_already_running", search_id=search_id)
            return
        try:
            run = run_search(db, s, claimed)
            db.commit()
        except Exception:
            db.rollback()
            failed = db.get(ProspectRun, claimed.id)
            if failed is not None and failed.status == "running":
                failed.status, failed.error, failed.finished_at = "failed", "Unexpected error", utcnow()
                db.commit()
            raise
        if run.new_companies:
            ids = list(db.scalars(select(ProspectCompany.id).where(
                ProspectCompany.search_id == s.id, ProspectCompany.research_status == "queued")))
            research_queued(db, ids=ids, limit=len(ids))


def research_by_id(company_id: str) -> None:
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        c = db.get(ProspectCompany, company_id)
        if c is None or c.status == "excluded" or c.research_status not in ("queued", "crawling"):
            return
        research_one(db, c)


def tick() -> dict:
    """Scheduler: due searches, then queued companies handed to research tasks."""
    from app.core.database import SessionLocal
    from app.tasks.prospects import run_search_task

    out = {"searches": 0, "researched": 0}
    with SessionLocal() as db:
        due = db.scalars(select(ProspectSearch).where(
            ProspectSearch.status == "active", ProspectSearch.schedule != "manual",
            ProspectSearch.next_run_at.is_not(None), ProspectSearch.next_run_at <= utcnow()).limit(5)).all()
        for s in due:
            if db.get(Application, s.application_id) is None:
                continue
            s.next_run_at = next_run(s.schedule)  # not picked up again while it runs
            db.commit()
            run_search_task.delay(s.id)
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
        "researched": db.scalar(base.where(ProspectCompany.research_status.not_in(("queued", "crawling")))) or 0,
        "queued": db.scalar(base.where(ProspectCompany.research_status.in_(("queued", "crawling")))) or 0,
        "decision_makers": db.scalar(people.where(ProspectPerson.seniority != "inbox")) or 0,
        "verified_emails": db.scalar(people.where(ProspectPerson.email_status.in_(GOOD_STATUSES + ("role",)))) or 0,
        "promoted": db.scalar(base.where(ProspectCompany.status == "promoted")) or 0,
    }
