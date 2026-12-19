"""Google Sheets sync: each application connects one Google account (an admin does it once, OAuth with PKCE, only the
`drive.file` scope) and adds feeds. A feed creates a new spreadsheet with a header row, then appends one row per
event: form submissions (optionally one form, with its answers as columns), new contacts, leads from lead sources,
bookings, new and won deals, payments received.

Events come from the same after-commit pipeline as webhooks (services/developers/events.py), so nothing is written
for a change that was rolled back. Rows are appended in a background job per feed (`append`), retried when Google
is unavailable; values are sent RAW, so a cell that starts with "=" stays text (no formula injection). When the
grant stops working the connection is marked "revoked" and the admin who connected it is told once."""
import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

import jwt
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import decrypt_str, encrypt_str
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models import Application, User, UserSession
from app.models.calendar import CalendarOAuthState
from app.models.forms import LeadForm
from app.models.sheets import SHEET_EVENTS, SheetFeed, SheetsConnection
from app.services.agency import oauth_hop
from app.services.calendar import google
from app.services.calendar.google import GoogleAuthError, GoogleError
from app.utils.time import utcnow

log = get_logger(__name__)
SCOPE = "https://www.googleapis.com/auth/drive.file"
SCOPES = ("openid", "email", SCOPE)
SHEETS_API = "https://sheets.googleapis.com/v4/spreadsheets"
STATE_TYPE = "gsheets_oauth"
STATE_TTL = 600
BROWSER_COOKIE = "lo_gsheets_oauth"
MAX_FEEDS = 20

EVENT_LABELS = {"form.submitted": "Form submissions", "contact.created": "New contacts",
                "lead.received": "Leads from lead sources", "booking.created": "New bookings",
                "deal.created": "New deals", "deal.won": "Won deals", "payment.received": "Payments received"}
_CONTACT = [("Name", "contact.full_name"), ("Email", "contact.email"), ("Phone", "contact.phone"),
            ("Company", "contact.company")]
PRESETS: dict[str, list[tuple[str, str]]] = {
    "form.submitted": [("Submitted at", "submission.created_at"), ("Form", "form.name"), *_CONTACT],
    "contact.created": [("Created at", "contact.created_at"), *_CONTACT, ("City", "contact.city"),
                        ("Source", "contact.source"), ("Tags", "contact.tags")],
    "lead.received": [("Received at", "event.created_at"), ("Lead source", "lead_source.name"), *_CONTACT,
                      ("City", "contact.city")],
    "booking.created": [("Booked at", "booking.created_at"), ("Booking page", "booking.booking_page.name"),
                        ("Starts", "booking.start_at"), ("Name", "booking.name"), ("Email", "booking.email"),
                        ("Phone", "booking.phone"), ("Host", "booking.host.name")],
    "deal.created": [("Created at", "deal.created_at"), ("Deal", "deal.title"), ("Amount", "deal.amount"),
                     ("Currency", "deal.currency"), ("Stage", "deal.stage_name"), ("Contact", "contact.full_name"),
                     ("Email", "contact.email"), ("Phone", "contact.phone")],
    "deal.won": [("Won at", "deal.closed_at"), ("Deal", "deal.title"), ("Amount", "deal.amount"),
                 ("Currency", "deal.currency"), ("Contact", "contact.full_name"), ("Email", "contact.email"),
                 ("Phone", "contact.phone")],
    "payment.received": [("Paid at", "payment.paid_at"), ("Amount", "payment.amount"),
                         ("Currency", "payment.currency"), ("UTR", "payment.reference"), ("For", "payment.note"),
                         ("Contact", "contact.full_name"), ("Email", "contact.email"), ("Phone", "contact.phone")],
}


def configured() -> bool:
    return google.configured()


def redirect_uri() -> str:
    return (f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{settings.API_V1_PREFIX}"
            "/integrations/google-sheets/oauth/callback")


def cookie_path() -> str:
    return f"{settings.API_V1_PREFIX}/integrations/google-sheets"


# ------------------------------------------------------------------ connection

def get(db: Session, application_id: str) -> SheetsConnection | None:
    return db.get(SheetsConnection, application_id)


def status(db: Session, ctx) -> dict:
    ctx.require(Perm.SETTINGS_READ)
    c = get(db, ctx.application_id) if configured() else None
    by = db.get(User, c.connected_by_id) if c and c.connected_by_id else None
    return {"configured": configured(), "status": c.status if c else "not_connected",
            "connected": bool(c and c.status == "connected"), "account_email": c.account_email if c else None,
            "connected_by": (by.full_name or by.email) if by else None, "last_error": c.last_error if c else None,
            "events": [{"key": k, "label": v} for k, v in EVENT_LABELS.items()]}


def _hash(v: str) -> str:
    return hashlib.sha256(v.encode()).hexdigest()


def start(db: Session, ctx, session_id: str | None, agency_host: str | None = None) -> tuple[str, str]:
    ctx.require(Perm.SETTINGS_WRITE)
    from app.services.billing import plans

    plans.require_feature(db, ctx.organization_id, "sheets_sync")
    if not configured():
        raise ValidationFailed("Google isn't set up on this server.", code="SHEETS_NOT_CONFIGURED")
    sess = db.get(UserSession, session_id) if session_id else None
    if sess is None or sess.user_id != ctx.user.id:
        raise ValidationFailed("Sign in again to connect Google Sheets.", code="SESSION_REQUIRED")
    now = utcnow()
    db.execute(delete(CalendarOAuthState).where(CalendarOAuthState.expires_at < now))
    verifier, browser = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
    row = CalendarOAuthState(user_id=ctx.user.id, session_family_id=sess.family_id, browser_hash=_hash(browser),
                             code_verifier_encrypted=encrypt_str(verifier), created_at=now,
                             expires_at=now + timedelta(seconds=STATE_TTL))
    db.add(row)
    db.flush()
    state = jwt.encode({"typ": STATE_TYPE, "uid": ctx.user.id, "fam": sess.family_id, "n": row.id,
                        "app": ctx.application_id, **oauth_hop.state_claims(agency_host),
                        "exp": int(time.time()) + STATE_TTL}, settings.SECRET_KEY,
                       algorithm="HS256")
    url = google.AUTHORIZE_URL + "?" + urlencode({
        "client_id": settings.GOOGLE_OAUTH_CLIENT_ID, "redirect_uri": redirect_uri(), "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": google.pkce_challenge(verifier), "code_challenge_method": "S256"})
    return url, browser


def _back(app_id: str | None, result: str) -> str:
    base = oauth_hop.frontend_base()
    return f"{base}/apps/{app_id}/integrations?sheets={result}" if app_id else f"{base}/?sheets={result}"


def callback(db: Session, *, code: str | None, state: str | None, error: str | None,
             browser_secret: str | None) -> str:
    from app.services.calendar.connections import _claims_from_id_token
    from app.services.tenancy import resolve_app_context

    try:
        st = jwt.decode(state or "", settings.SECRET_KEY, algorithms=["HS256"])
        if st.get("typ") != STATE_TYPE or not st.get("n") or not st.get("app"):
            raise jwt.InvalidTokenError("wrong type")
    except jwt.PyJWTError:
        return _back(None, "invalid_state")
    app_id = st["app"]
    row = db.get(CalendarOAuthState, st["n"])
    if row is None:
        return _back(app_id, "invalid_state")
    db.delete(row)
    db.commit()
    now = utcnow()
    if (row.expires_at < now or row.user_id != st.get("uid") or row.session_family_id != st.get("fam")
            or not browser_secret or not hmac.compare_digest(row.browser_hash, _hash(browser_secret))):
        return _back(app_id, "invalid_state")
    live = db.scalar(select(UserSession.id).where(
        UserSession.user_id == row.user_id, UserSession.family_id == row.session_family_id,
        UserSession.revoked_at.is_(None), UserSession.expires_at > now).limit(1))
    user = db.get(User, row.user_id)
    if live is None or user is None or not user.is_active:
        return _back(app_id, "invalid_state")
    try:
        ctx = resolve_app_context(db, user, app_id)
        ctx.require(Perm.SETTINGS_WRITE)
    except Exception:  # noqa: BLE001 - lost access since starting: refuse
        return _back(app_id, "invalid_state")
    if error or not code:
        return _back(app_id, "cancelled")
    try:
        tok = google._json(google._send("POST", google.TOKEN_URL, data={
            "code": code[:2000], "client_id": settings.GOOGLE_OAUTH_CLIENT_ID,
            "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET, "redirect_uri": redirect_uri(),
            "grant_type": "authorization_code", "code_verifier": decrypt_str(row.code_verifier_encrypted)}))
    except (GoogleError, ValueError) as exc:
        log.warning("sheets_oauth_exchange_failed", error=str(exc)[:200])
        return _back(app_id, "error")
    granted = set(str(tok.get("scope") or "").split())
    if not tok.get("refresh_token") or not tok.get("access_token"):
        return _back(app_id, "error")
    if SCOPE not in granted:
        try:
            google.revoke(tok["refresh_token"])
        except GoogleError:
            pass
        return _back(app_id, "missing_scopes")
    c = get(db, app_id)
    if c is None:
        c = SheetsConnection(application_id=app_id, organization_id=ctx.organization_id)
        db.add(c)
    c.connected_by_id, c.status, c.last_error = user.id, "connected", None
    c.account_email = str(_claims_from_id_token(tok.get("id_token")).get("email") or "")[:320] or None
    c.refresh_token_encrypted = encrypt_str(tok["refresh_token"])
    c.access_token_encrypted = encrypt_str(tok["access_token"])
    c.access_token_expires_at = now + timedelta(seconds=int(tok.get("expires_in") or 3600))
    from app.services import audit_service

    audit_service.record(db, "sheets.connected", actor_user_id=user.id, organization_id=ctx.organization_id,
                         application_id=app_id, target_type="application", target_id=app_id,
                         summary="Connected Google Sheets")
    db.commit()
    return _back(app_id, "connected")


def disconnect(db: Session, ctx) -> None:
    ctx.require(Perm.SETTINGS_WRITE)
    c = get(db, ctx.application_id)
    if c is None:
        raise NotFound("Google Sheets isn't connected")
    if c.refresh_token_encrypted:
        try:
            google.revoke(decrypt_str(c.refresh_token_encrypted))
        except (GoogleError, ValueError):
            pass
    db.delete(c)


class SheetsRevoked(Exception):
    pass


def _token(db: Session, c: SheetsConnection, force: bool = False) -> str:
    if c.status != "connected" or not c.refresh_token_encrypted:
        raise SheetsRevoked()
    now = utcnow()
    if not force and c.access_token_encrypted and c.access_token_expires_at and \
            c.access_token_expires_at > now + timedelta(seconds=60):
        return decrypt_str(c.access_token_encrypted)
    try:
        tok = google.refresh(decrypt_str(c.refresh_token_encrypted))
    except GoogleAuthError as exc:
        if exc.reason == "invalid_grant":
            _revoked(db, c)
            raise SheetsRevoked() from exc
        raise
    c.access_token_encrypted = encrypt_str(tok["access_token"])
    c.access_token_expires_at = now + timedelta(seconds=int(tok.get("expires_in") or 3600))
    db.flush()
    return tok["access_token"]


def _revoked(db: Session, c: SheetsConnection) -> None:
    from app.services.notification_service import notify

    first = c.status == "connected"
    c.status, c.refresh_token_encrypted, c.access_token_encrypted = "revoked", None, None
    c.last_error = "Google access was removed or expired"
    if first and c.connected_by_id:
        notify(db, c.connected_by_id, type_="integration_disconnected", title="Google Sheets disconnected",
               body="Lead Orbit can no longer add rows to your spreadsheets. Reconnect Google Sheets in Integrations "
                    "Integrations.", link=f"/apps/{c.application_id}/integrations", level="warning",
               organization_id=c.organization_id, application_id=c.application_id)


def _call(db: Session, c: SheetsConnection, method: str, url: str, **kw) -> dict:
    try:
        return google._json(google._send(method, url, headers={"Authorization": f"Bearer {_token(db, c)}"}, **kw))
    except GoogleAuthError:
        return google._json(google._send(method, url, headers={
            "Authorization": f"Bearer {_token(db, c, force=True)}"}, **kw))


# ------------------------------------------------------------------ feeds

def feed_out(f: SheetFeed) -> dict:
    return {"id": f.id, "name": f.name, "event": f.event, "event_label": EVENT_LABELS.get(f.event, f.event),
            "form_id": f.form_id, "spreadsheet_url": f.spreadsheet_url, "columns": [c["label"] for c in f.columns],
            "enabled": f.enabled, "rows_sent": f.rows_sent, "last_row_at": f.last_row_at,
            "last_error": f.last_error, "created_at": f.created_at}


def list_feeds(db: Session, ctx) -> list[SheetFeed]:
    ctx.require(Perm.SETTINGS_READ)
    return list(db.scalars(select(SheetFeed).where(SheetFeed.application_id == ctx.application_id)
                           .order_by(SheetFeed.created_at)))


def _feed(db: Session, ctx, feed_id: str) -> SheetFeed:
    f = db.get(SheetFeed, feed_id) if feed_id else None
    if f is None or f.application_id != ctx.application_id:
        raise NotFound("Sheet feed not found")
    return f


def columns_for(db: Session, event: str, form: LeadForm | None) -> list[dict]:
    cols = [{"label": label, "path": path} for label, path in PRESETS[event]]
    if event == "form.submitted" and form is not None:
        d = form.published or form.draft or {}
        std = {"full_name", "first_name", "last_name", "email", "phone", "company"}
        for f in d.get("fields") or []:
            if f.get("type") in ("heading", "paragraph", "divider", "hidden") or not f.get("id"):
                continue
            if ((f.get("map_to") or {}).get("key") in std) and (f.get("map_to") or {}).get("kind") == "standard":
                continue  # already a contact column
            cols.append({"label": (f.get("label") or f["id"])[:100], "path": f"submission.values.{f['id']}"})
        cols += [{"label": "Page", "path": "submission.page_url"},
                 {"label": "UTM source", "path": "submission.utm.utm_source"},
                 {"label": "UTM campaign", "path": "submission.utm.utm_campaign"}]
    return cols[:60]


def create_feed(db: Session, ctx, *, name: str, event: str, form_id: str | None) -> SheetFeed:
    ctx.require(Perm.SETTINGS_WRITE)
    from app.services.billing import plans

    plans.require_feature(db, ctx.organization_id, "sheets_sync")
    if event not in SHEET_EVENTS:
        raise ValidationFailed("Choose what to send to the sheet", code="INVALID_EVENT", details={"field": "event"})
    c = get(db, ctx.application_id)
    if c is None or c.status != "connected":
        raise ValidationFailed("Connect Google Sheets first", code="SHEETS_NOT_CONNECTED")
    n = len(list_feeds(db, ctx))
    if n >= MAX_FEEDS:
        raise ValidationFailed(f"An application can have up to {MAX_FEEDS} sheet feeds", code="TOO_MANY_FEEDS")
    form = None
    if form_id:
        if event != "form.submitted":
            raise ValidationFailed("Only form submission feeds can pick a form", code="INVALID_REFERENCE")
        form = db.get(LeadForm, form_id)
        if form is None or form.application_id != ctx.application_id:
            raise ValidationFailed("Form not found", code="INVALID_REFERENCE", details={"field": "form_id"})
    title = (name or "").strip()[:120] or (f"{form.name} submissions" if form else EVENT_LABELS[event])
    cols = columns_for(db, event, form)
    app = db.get(Application, ctx.application_id)
    try:
        sheet = _call(db, c, "POST", SHEETS_API, json={
            "properties": {"title": f"{title} (Lead Orbit)"[:200],
                           "timeZone": (app.timezone if app else None) or "Asia/Kolkata"},
            "sheets": [{"properties": {"title": "Rows", "gridProperties": {"frozenRowCount": 1}}}]})
        sid = sheet["spreadsheetId"]
        _call(db, c, "POST", f"{SHEETS_API}/{quote(sid, safe='')}/values/{quote('Rows!A1', safe='')}:append",
              params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
              json={"values": [[col["label"] for col in cols]]})
    except SheetsRevoked as exc:
        db.commit()
        raise ValidationFailed("Your Google Sheets connection stopped working. Reconnect it.",
                               code="SHEETS_REVOKED") from exc
    except (GoogleError, KeyError) as exc:
        raise ValidationFailed("Couldn't create the spreadsheet in Google. Try again in a minute.",
                               code="SHEETS_UNAVAILABLE") from exc
    f = SheetFeed(organization_id=ctx.organization_id, application_id=ctx.application_id, name=title, event=event,
                  form_id=form.id if form else None, spreadsheet_id=sid,
                  spreadsheet_url=str(sheet.get("spreadsheetUrl") or
                                      f"https://docs.google.com/spreadsheets/d/{sid}/edit")[:300],
                  sheet_name="Rows", columns=cols, enabled=True, rows_sent=0, created_by_id=ctx.user.id)
    db.add(f)
    db.flush()
    return f


def update_feed(db: Session, ctx, feed_id: str, *, enabled: bool | None, name: str | None) -> SheetFeed:
    ctx.require(Perm.SETTINGS_WRITE)
    f = _feed(db, ctx, feed_id)
    if enabled is not None:
        f.enabled = enabled
        if enabled:
            f.last_error = None
    if name:
        f.name = name.strip()[:120] or f.name
    return f


def delete_feed(db: Session, ctx, feed_id: str) -> None:
    """Stops the feed; the spreadsheet stays in the person's Drive."""
    ctx.require(Perm.SETTINGS_WRITE)
    db.delete(_feed(db, ctx, feed_id))


# ------------------------------------------------------------------ rows

def _dig(data: dict, path: str):
    cur = data
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _cell(v, tz: ZoneInfo, key: str):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, list):
        return ", ".join(str(x) for x in v)
    if isinstance(v, dict):
        return ", ".join(f"{k}: {x}" for k, x in v.items())
    if isinstance(v, str) and (key.endswith("_at") or key.endswith(".start_at")) and len(v) >= 19 and v[10] == "T":
        try:
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
            return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone(tz).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            pass
    return v if isinstance(v, int | float) else str(v)[:5000]


def row_for(feed: SheetFeed, data: dict, tz: ZoneInfo) -> list:
    return [_cell(_dig(data, col["path"]), tz, col["path"]) for col in feed.columns]


def feeds_for(db: Session, events: list[dict]) -> dict[str, list[dict]]:
    """{feed id: [events]} for enabled feeds of connected applications."""
    app_ids = {e["application_id"] for e in events}
    feeds = list(db.scalars(select(SheetFeed).where(SheetFeed.application_id.in_(app_ids),
                                                    SheetFeed.enabled.is_(True))))
    out: dict[str, list[dict]] = {}
    for f in feeds:
        for e in events:
            if e["application_id"] != f.application_id or e["type"] != f.event:
                continue
            if f.form_id and (e.get("data") or {}).get("form_id") != f.form_id:
                continue
            out.setdefault(f.id, []).append(e)
    return out


def append(db: Session, feed_id: str, events: list[dict]) -> int:
    """Background job: append one row per event to the feed's sheet. Raises GoogleUnavailable to be retried."""
    from app.services.developers.events import build_data

    f = db.get(SheetFeed, feed_id)
    if f is None or not f.enabled:
        return 0
    c = get(db, f.application_id)
    if c is None or c.status != "connected":
        return 0
    from app.services.billing import plans

    if not plans.has_feature(db, f.organization_id, "sheets_sync"):
        return 0  # moved to Starter: rows stop until they're on Pro again
    app = db.get(Application, f.application_id)
    try:
        tz = ZoneInfo((app.timezone if app else None) or "Asia/Kolkata")
    except Exception:  # noqa: BLE001
        tz = ZoneInfo("UTC")
    rows = []
    for ev in events:
        data = build_data(db, ev)
        if data is not None:
            rows.append(row_for(f, {**data, "event": {"created_at": ev.get("created_at")}}, tz))
    if not rows:
        return 0
    rng = quote(f"{f.sheet_name}!A1", safe="")
    try:
        _call(db, c, "POST", f"{SHEETS_API}/{quote(f.spreadsheet_id, safe='')}/values/{rng}:append",
              params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"}, json={"values": rows})
    except SheetsRevoked:
        db.commit()
        return 0
    except google.GoogleUnavailable:
        db.rollback()
        raise
    except GoogleError as exc:  # e.g. the spreadsheet was deleted (404) or access removed (403)
        db.rollback()
        f = db.get(SheetFeed, feed_id)
        f.last_error, f.last_error_at = str(exc)[:255], utcnow()
        if exc.status in (403, 404):
            f.enabled = False
            f.last_error = "The spreadsheet was deleted or Lead Orbit lost access to it. The feed was turned off."
        db.commit()
        return 0
    f.rows_sent = (f.rows_sent or 0) + len(rows)
    f.last_row_at, f.last_error = utcnow(), None
    db.commit()
    return len(rows)
