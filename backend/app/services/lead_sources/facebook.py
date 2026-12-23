"""Facebook & Instagram lead ads: a lead source (kind "facebook") connected to a Facebook Page.

* Connect: Facebook Login (signed state + single-use nonce row + browser cookie, as for Google and WhatsApp). The
  Pages the person manages wait, encrypted, for a few minutes while they choose one; the chosen Page is subscribed
  to Meta's `leadgen` events and its token is kept encrypted.
* Real time: Meta's webhook (services/whatsapp/webhooks.py, object "page", field "leadgen") carries only the lead's
  id; the lead is read from Meta with the Page token and goes through the same intake as every other lead source
  (contact upsert, dedupe, tags, owner, "lead_received" automations, notifications). Meta's lead id is the
  external id, so a lead delivered twice (webhook retry, or webhook and poll) is added once.
* Safety net: a poll every 15 minutes picks up leads a webhook missed; "Fetch recent leads" reads the last 7 days.
* Instagram lead ads come through the Facebook Page they are linked to; their platform is shown on the lead.
* A test Page (before Meta approves the app, and in tests) makes up leads and never calls Meta."""
import hashlib
import hmac
import json
import secrets
import time
from datetime import timedelta

import httpx
import jwt
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import decrypt_str, encrypt_str
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import User, UserSession
from app.models.calendar import CalendarOAuthState
from app.models.lead_sources import LeadSource, MetaLeadPage
from app.providers import meta_leads as meta
from app.providers.whatsapp.client import MetaError
from app.services import audit_service
from app.services.agency import oauth_hop
from app.utils.time import utcnow

log = get_logger(__name__)
STATE_TYPE = "fb_leads"
STATE_TTL = 900
PENDING_TTL = timedelta(minutes=15)
BROWSER_COOKIE = "lo_fb_leads"
POLL_EVERY = timedelta(minutes=15)
POLL_OVERLAP = timedelta(minutes=10)
AUTH_ERRORS = {"190", "102", "10", "200"}  # expired / revoked token or a lost permission


def configured() -> bool:
    return settings.lead_ads_live


def redirect_uri() -> str:
    return f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{settings.API_V1_PREFIX}/integrations/facebook-leads/callback"


def cookie_path() -> str:
    return f"{settings.API_V1_PREFIX}/integrations/facebook-leads"


def _hash(v: str) -> str:
    return hashlib.sha256(v.encode()).hexdigest()


def enabled() -> bool:
    return bool(settings.LEAD_ADS_ENABLED)


def require_enabled() -> None:
    if not enabled():
        raise ValidationFailed("Facebook & Instagram lead ads are coming soon.", code="LEAD_ADS_COMING_SOON")


def _source(db: Session, ctx, source_id: str, write: bool = True, allow_off: bool = False) -> LeadSource:
    """The facebook source, checked for the caller. Writes are refused while lead ads are coming soon, except
    the ones that only clean up (disconnecting a Page connected earlier)."""
    if write and not allow_off:
        require_enabled()
    ctx.require(Perm.LEAD_SOURCES_WRITE if write else Perm.LEAD_SOURCES_READ)
    s = db.get(LeadSource, source_id) if source_id else None
    if s is None or s.application_id != ctx.application_id:
        raise NotFound("Lead source not found")
    if s.kind != "facebook":
        raise ValidationFailed("This isn't a Facebook & Instagram lead ads source", code="NOT_FACEBOOK")
    return s


def page_of(db: Session, source_id: str) -> MetaLeadPage | None:
    return db.scalar(select(MetaLeadPage).where(MetaLeadPage.source_id == source_id))


def _page_row(db: Session, s: LeadSource) -> MetaLeadPage:
    p = page_of(db, s.id)
    if p is None:
        p = MetaLeadPage(organization_id=s.organization_id, application_id=s.application_id, source_id=s.id,
                         status="pending", form_ids=[], simulated=False)
        db.add(p)
        db.flush()
    return p


def page_out(db: Session, s: LeadSource) -> dict | None:
    if s.kind != "facebook":
        return None
    p = page_of(db, s.id)
    pending = bool(p and p.pending_pages_encrypted and p.pending_expires_at and p.pending_expires_at > utcnow())
    return {"live": configured(), "connected": bool(p and p.status == "connected"),
            "status": p.status if p else "not_connected", "page_id": p.page_id if p else None,
            "page_name": p.page_name if p else None, "simulated": bool(p and p.simulated),
            "form_ids": list(p.form_ids or []) if p else [], "last_error": p.last_error if p else None,
            "last_lead_at": p.last_lead_at if p else None, "polled_until": p.polled_until if p else None,
            "choosing_page": pending}


def _audit(db: Session, ctx, action: str, s: LeadSource, summary: str) -> None:
    audit_service.record(db, action, actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="lead_source", target_id=s.id, summary=summary[:255])


# ------------------------------------------------------------------ connecting a Page


def start(db: Session, ctx, source_id: str, session_id: str | None,
          agency_host: str | None = None) -> tuple[str, str]:
    """Facebook Login URL and the browser secret to set as a cookie."""
    s = _source(db, ctx, source_id)
    if not configured():
        raise ValidationFailed("Facebook isn't set up on this server yet. Use a test Page for now.",
                               code="META_NOT_CONFIGURED")
    sess = db.get(UserSession, session_id) if session_id else None
    if sess is None or sess.user_id != ctx.user.id:
        raise ValidationFailed("Sign in again to connect Facebook.", code="SESSION_REQUIRED")
    now = utcnow()
    db.execute(delete(CalendarOAuthState).where(CalendarOAuthState.expires_at < now))
    browser = secrets.token_urlsafe(32)
    row = CalendarOAuthState(user_id=ctx.user.id, session_family_id=sess.family_id, browser_hash=_hash(browser),
                             code_verifier_encrypted=encrypt_str(secrets.token_urlsafe(16)), created_at=now,
                             expires_at=now + timedelta(seconds=STATE_TTL))
    db.add(row)
    db.flush()
    state = jwt.encode({"typ": STATE_TYPE, "uid": ctx.user.id, "fam": sess.family_id, "n": row.id,
                        "app": ctx.application_id, "src": s.id, "exp": int(time.time()) + STATE_TTL,
                        **oauth_hop.state_claims(agency_host)},
                       settings.SECRET_KEY, algorithm="HS256")
    return meta.login_url(redirect_uri(), state), browser


def _back(app_id: str | None, source_id: str | None, result: str) -> str:
    base = oauth_hop.frontend_base()
    if app_id and source_id:
        return f"{base}/apps/{app_id}/lead-sources/{source_id}?facebook={result}"
    return f"{base}/?facebook={result}"


def callback(db: Session, *, code: str | None, state: str | None, error: str | None,
             browser_secret: str | None) -> str:
    """Finish Facebook Login and return where to send the browser."""
    from app.services.tenancy import resolve_app_context

    try:
        st = jwt.decode(state or "", settings.SECRET_KEY, algorithms=["HS256"])
        if st.get("typ") != STATE_TYPE or not st.get("n") or not st.get("app") or not st.get("src"):
            raise jwt.InvalidTokenError("wrong type")
    except jwt.PyJWTError:
        return _back(None, None, "invalid_state")
    app_id, source_id = st["app"], st["src"]
    row = db.get(CalendarOAuthState, st["n"])
    if row is None:
        return _back(app_id, source_id, "invalid_state")
    db.delete(row)
    db.commit()
    now = utcnow()
    if (row.expires_at < now or row.user_id != st.get("uid") or row.session_family_id != st.get("fam")
            or not browser_secret or not hmac.compare_digest(row.browser_hash, _hash(browser_secret))):
        return _back(app_id, source_id, "invalid_state")
    live = db.scalar(select(UserSession.id).where(
        UserSession.user_id == row.user_id, UserSession.family_id == row.session_family_id,
        UserSession.revoked_at.is_(None), UserSession.expires_at > now).limit(1))
    user = db.get(User, row.user_id)
    if live is None or user is None or not user.is_active:
        return _back(app_id, source_id, "invalid_state")
    try:
        ctx = resolve_app_context(db, user, app_id)
        s = _source(db, ctx, source_id)
    except Exception:  # noqa: BLE001 - lost access (or the source) since starting: refuse
        return _back(app_id, source_id, "invalid_state")
    if error or not code:
        return _back(app_id, source_id, "cancelled")
    try:
        token = meta.exchange_code(code[:2000], redirect_uri())
        pages = meta.managed_pages(token)
    except (MetaError, httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("facebook_leads_login_failed", error=type(exc).__name__, code=getattr(exc, "code", None))
        return _back(app_id, source_id, "error")
    if not pages:
        return _back(app_id, source_id, "no_pages")
    p = _page_row(db, s)
    p.pending_pages_encrypted = encrypt_str(json.dumps(pages))
    p.pending_expires_at = now + PENDING_TTL
    p.connected_by_id = user.id
    db.commit()
    if len(pages) == 1:
        try:
            choose_page(db, ctx, s.id, pages[0]["id"])
            db.commit()
            return _back(app_id, source_id, "connected")
        except ValidationFailed as exc:
            db.rollback()
            return _back(app_id, source_id, "in_use" if exc.code == "PAGE_IN_USE" else "error")
    return _back(app_id, source_id, "choose_page")


def _pending(p: MetaLeadPage | None) -> list[dict]:
    if not p or not p.pending_pages_encrypted or not p.pending_expires_at or p.pending_expires_at < utcnow():
        return []
    try:
        return json.loads(decrypt_str(p.pending_pages_encrypted))
    except Exception:  # noqa: BLE001
        return []


def pending_pages(db: Session, ctx, source_id: str) -> list[dict]:
    """The Pages to choose from after Facebook Login (names and ids only, never tokens)."""
    s = _source(db, ctx, source_id)
    return [{"id": x["id"], "name": x["name"], "in_use": in_use_elsewhere(db, x["id"], s.id)}
            for x in _pending(page_of(db, s.id))]


def in_use_elsewhere(db: Session, page_id: str, source_id: str) -> bool:
    """One Facebook Page feeds one lead source (Meta's webhook is routed by Page)."""
    return bool(db.scalar(select(MetaLeadPage.id).where(MetaLeadPage.page_id == page_id,
                                                        MetaLeadPage.status == "connected",
                                                        MetaLeadPage.source_id != source_id)))


def choose_page(db: Session, ctx, source_id: str, page_id: str) -> MetaLeadPage:
    s = _source(db, ctx, source_id)
    p = page_of(db, s.id)
    chosen = next((x for x in _pending(p) if x["id"] == str(page_id)), None)
    if p is None or chosen is None:
        raise ValidationFailed("Sign in with Facebook again and choose the Page.", code="CHOOSE_AGAIN")
    if in_use_elsewhere(db, chosen["id"], s.id):
        raise ValidationFailed("This Page already sends its leads to another Lead Orbit lead source. Disconnect it "
                               "there first.", code="PAGE_IN_USE")
    client = meta.MetaLeads(chosen["id"], chosen["access_token"])
    try:
        client.subscribe()
    except (MetaError, httpx.HTTPError) as exc:
        raise ValidationFailed(f"Facebook didn't let Lead Orbit receive this Page's leads: {exc}",
                               code="SUBSCRIBE_FAILED") from exc
    if p.page_id and p.page_id != chosen["id"]:
        p.form_ids = []
    p.page_id, p.page_name = chosen["id"], chosen["name"][:200]
    p.page_token_encrypted = encrypt_str(chosen["access_token"])
    p.simulated, p.status, p.last_error = False, "connected", None
    p.pending_pages_encrypted, p.pending_expires_at = None, None
    p.polled_until = utcnow()
    _audit(db, ctx, "lead_source.facebook_connected", s, f"Connected Facebook Page {p.page_name} to {s.name}")
    return p


def connect_test(db: Session, ctx, source_id: str) -> MetaLeadPage:
    """A test Page that never reaches Meta: for trying lead ads before Meta approves the app."""
    s = _source(db, ctx, source_id)
    if configured():
        raise ValidationFailed("This server reads real Facebook leads; connect your Page with Facebook instead.",
                               code="LIVE_MODE")
    p = _page_row(db, s)
    p.page_id, p.page_name, p.page_token_encrypted = f"sim-page-{s.id}", "Test Page", None
    p.simulated, p.status, p.last_error = True, "connected", None
    p.pending_pages_encrypted, p.pending_expires_at = None, None
    p.connected_by_id, p.polled_until = ctx.user.id if ctx.user else None, utcnow()
    _audit(db, ctx, "lead_source.facebook_connected", s, f"Connected a test Facebook Page to {s.name}")
    return p


def disconnect(db: Session, ctx, source_id: str) -> None:
    s = _source(db, ctx, source_id, allow_off=True)
    p = page_of(db, s.id)
    if p is None or p.status != "connected":
        raise NotFound("No Facebook Page is connected")
    try:
        meta.for_page(p).unsubscribe()
    except (MetaError, httpx.HTTPError):
        pass  # best effort: the token may already be revoked
    p.status, p.page_token_encrypted = "disconnected", None
    _audit(db, ctx, "lead_source.facebook_disconnected", s, f"Disconnected Facebook Page {p.page_name} from {s.name}")


def forms(db: Session, ctx, source_id: str) -> list[dict]:
    s = _source(db, ctx, source_id, write=False)
    p = page_of(db, s.id)
    if p is None or p.status != "connected":
        return []
    try:
        return meta.for_page(p).forms()
    except (MetaError, httpx.HTTPError) as exc:
        raise ValidationFailed(f"Couldn't read the Page's lead forms from Facebook: {exc}", code="META_ERROR") from exc


def set_forms(db: Session, ctx, source_id: str, form_ids: list[str]) -> MetaLeadPage:
    s = _source(db, ctx, source_id)
    p = page_of(db, s.id)
    if p is None or p.status != "connected":
        raise ValidationFailed("Connect a Facebook Page first", code="NOT_CONNECTED")
    p.form_ids = [str(f)[:64] for f in dict.fromkeys(form_ids)][:100]
    return p


# ------------------------------------------------------------------ leads in


def to_payload(lead: dict, page: MetaLeadPage) -> dict:
    """A Meta lead as an intake payload: each answer under its question's name, plus where it came from."""
    out: dict = {}
    for f in lead.get("field_data") or []:
        name = str(f.get("name") or "").strip()
        vals = [str(v) for v in (f.get("values") or []) if v not in (None, "")]
        if name and vals:
            out[name[:80]] = ", ".join(vals)[:2000]
    platform = str(lead.get("platform") or "").lower()
    out["meta_lead_id"] = str(lead.get("id") or "")
    out["meta_form_id"] = str(lead.get("form_id") or "")
    out["lead_platform"] = "Instagram" if platform in ("ig", "instagram") else "Facebook"
    for k, label in (("campaign_name", "ad_campaign"), ("adset_name", "ad_set"), ("ad_name", "ad")):
        if lead.get(k):
            out[label] = str(lead[k])[:200]
    if page.page_name:
        out["facebook_page"] = page.page_name
    return out


def ingest(db: Session, page: MetaLeadPage, leads: list[dict], via: str) -> int:
    """Run Meta leads through the source's intake. Returns how many became (or updated) contacts."""
    from app.services.lead_sources import intake

    s = db.get(LeadSource, page.source_id)
    if s is None or not s.enabled:
        return 0
    wanted = set(page.form_ids or [])
    payloads = [to_payload(x, page) for x in leads if x.get("id") and (not wanted or str(x.get("form_id")) in wanted)]
    if not payloads:
        return 0
    results = intake.receive(db, s, payloads, ip=None, via=via)
    page.last_lead_at = utcnow()
    return sum(1 for r in results if r.contact is not None and not r.duplicate)


def _fail(page: MetaLeadPage, exc: Exception) -> None:
    code = str(getattr(exc, "code", "") or "")
    page.last_error = f"Facebook: {exc}"[:500]
    if code in AUTH_ERRORS:
        page.status = "error"  # the token was revoked or a permission lost: reconnect needed


def handle_webhook(db: Session, value: dict) -> int:
    """Meta's leadgen event ({leadgen_id, page_id, form_id, ...}): read the lead and take it in."""
    if not enabled():
        return 0
    page_id, leadgen_id = str(value.get("page_id") or ""), str(value.get("leadgen_id") or "")
    if not page_id or not leadgen_id:
        return 0
    page = db.scalar(select(MetaLeadPage).where(MetaLeadPage.page_id == page_id, MetaLeadPage.status == "connected")
                     .order_by(MetaLeadPage.created_at).limit(1))
    if page is None:
        return 0
    if page.form_ids and str(value.get("form_id") or "") not in set(page.form_ids):
        return 0
    try:
        lead = meta.for_page(page).lead(leadgen_id)
    except MetaError as exc:
        _fail(page, exc)
        if exc.transient:
            raise
        return 0
    return ingest(db, page, [lead], via="push")


def poll(db: Session, page: MetaLeadPage, since=None) -> int:
    """Read leads created since `since` (default: where the last poll stopped, minus an overlap) from every
    accepted form. Duplicates of webhook leads are skipped by Meta's lead id."""
    start_at = since or ((page.polled_until or utcnow() - timedelta(days=1)) - POLL_OVERLAP)
    started = utcnow()
    client = meta.for_page(page)
    n = 0
    try:
        wanted = set(page.form_ids or [])
        for f in client.forms():
            if wanted and f["id"] not in wanted:
                continue
            n += ingest(db, page, client.form_leads(f["id"], start_at), via="pull")
    except (MetaError, httpx.HTTPError) as exc:
        _fail(page, exc)
        return n
    page.polled_until = started
    page.last_error = None
    return n


def fetch_recent(db: Session, ctx, source_id: str, days: int = 7) -> dict:
    s = _source(db, ctx, source_id)
    p = page_of(db, s.id)
    if p is None or p.status != "connected":
        raise ValidationFailed("Connect a Facebook Page first", code="NOT_CONNECTED")
    p.last_error = None
    n = poll(db, p, since=utcnow() - timedelta(days=max(1, min(days, 90))))
    # A Facebook error is returned (not raised) so the Page's new status, e.g. "needs reconnecting", is kept.
    return {"added": n, "error": p.last_error}


def simulate_lead(db: Session, ctx, source_id: str, platform: str = "fb") -> dict:
    """A test Page only: pretend Meta sent a new lead (the same path as the real webhook)."""
    s = _source(db, ctx, source_id)
    p = page_of(db, s.id)
    if p is None or p.status != "connected" or not p.simulated or configured():
        raise ValidationFailed("Only available on a test Page.", code="NOT_TEST_PAGE")
    lead = meta.SimulatedLeads.sample(platform=platform)
    n = ingest(db, p, [lead], via="push")
    return {"added": n}


def poll_due() -> int:
    """Celery beat: poll each connected real Page every 15 minutes (nothing while lead ads are coming soon)."""
    if not enabled():
        return 0
    from app.core.database import SessionLocal

    n = 0
    with SessionLocal() as db:
        cutoff = utcnow() - POLL_EVERY
        ids = list(db.scalars(select(MetaLeadPage.id).where(
            MetaLeadPage.status == "connected", MetaLeadPage.simulated.is_(False),
            (MetaLeadPage.polled_until.is_(None)) | (MetaLeadPage.polled_until < cutoff)).limit(200)))
        for pid in ids:
            page = db.get(MetaLeadPage, pid)
            try:
                n += poll(db, page)
                db.commit()
            except Exception:  # noqa: BLE001 - one Page must not stop the others
                db.rollback()
                log.exception("facebook_leads_poll_failed", page_id=pid)
    return n
