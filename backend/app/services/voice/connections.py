"""The business's own phone provider accounts (Exotel, Plivo, Twilio) and the numbers in them.

* Connecting: the business pastes its account's API credentials. In live mode they are checked with the provider
  (a wrong key is refused) and the account's numbers are imported; credentials are stored encrypted and never shown
  again. Exotel's numbers API isn't open to every account, so numbers can also be added by hand.
* Each number gets a kind (India: 140-series, 160-series or regular; US: local or toll-free) and can be used for
  outbound calls, and/or answered by an AI agent (services/voice/receptionist.py).
* Callback and stream URLs carry the connection's random webhook_token (and, for one call, a token bound to the
  call), so a request proves which connection and call it is for. Twilio's requests are also signed.
* Calls, numbers and the provider's own registration (India: DLT, 140/160-series) are paid to and arranged with the
  provider by the business; Lead Orbit charges per AI minute for the speech and the AI.
* A managed connection is Lead Orbit's own Vobiz sub-account for the workspace, holding numbers bought in the app
  (services/voice/shop.py). It is listed with the others, but its credentials can't be seen, changed or removed
  here, and its numbers are released through the shop (the wallet pays their rent).
"""
import re
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import crypto
from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.permissions import Perm
from app.models.voice import VoiceCallerId, VoiceConnection, VoiceReceptionist
from app.services import audit_service
from app.services.email import render
from app.services.voice.numbers import CALL_PROVIDERS, KIND_LABELS, KINDS, PLIVO_LIKE, PROVIDERS
from app.utils.contact_normalize import InvalidValue, parse_phone
from app.utils.time import utcnow

log = get_logger(__name__)
MAX_CONNECTIONS = 5
MAX_NUMBERS = 200

# What each provider needs, for the connect form (key, label, secret?).
FIELDS = {
    "exotel": [("account_sid", "Account SID", False), ("api_key", "API key", False),
               ("api_token", "API token", True)],
    "plivo": [("auth_id", "Auth ID", False), ("auth_token", "Auth token", True)],
    "twilio": [("account_sid", "Account SID", False), ("auth_token", "Auth token", True)],
}
NAMES = {"exotel": "Exotel", "plivo": "Plivo", "twilio": "Twilio", "vobiz": "Lead Orbit"}
EXOTEL_REGIONS = ("api.in.exotel.com", "api.exotel.com")


# ------------------------------------------------------------------ provider clients


def creds(conn: VoiceConnection) -> dict:
    return crypto.decrypt_json(conn.credentials)


def client_for(conn: VoiceConnection):
    """The provider API client for this connection (live calls and account checks)."""
    c = creds(conn)
    if conn.provider == "twilio":
        from app.providers.voice.twilio import TwilioVoiceProvider

        return TwilioVoiceProvider(c["account_sid"], c["auth_token"])
    if conn.provider == "vobiz":
        from app.providers.voice.vobiz import VobizVoiceProvider

        return VobizVoiceProvider(c["auth_id"], c["auth_token"])
    if conn.provider == "plivo":
        from app.providers.voice.plivo import PlivoVoiceProvider

        return PlivoVoiceProvider(c["auth_id"], c["auth_token"])
    from app.providers.voice.exotel import ExotelVoiceProvider

    return ExotelVoiceProvider(c["api_key"], c["api_token"], c["account_sid"], conn.region or EXOTEL_REGIONS[0])


def by_token(db: Session, provider: str, token: str) -> VoiceConnection | None:
    if not token or len(token) < 20:
        return None
    conn = db.scalar(select(VoiceConnection).where(VoiceConnection.webhook_token == token))
    return conn if conn is not None and conn.provider == provider else None


SID_RE = re.compile(r"[A-Za-z0-9_-]{8,80}")
ID_RE = re.compile(r"[A-Za-z0-9_-]{2,80}")


def inbound_is_real(conn: VoiceConnection, sid: str | None) -> bool:
    """Plivo and Exotel don't sign incoming calls: before an AI agent (paid by the minute) answers one, ask the
    provider whether this account really has that call in progress. Twilio's requests are signed instead."""
    if conn.provider == "twilio" or not settings.voice_live:
        return True
    if not sid or not SID_RE.fullmatch(sid):
        return False
    try:
        return bool(client_for(conn).call_live(sid))
    except Exception as exc:  # noqa: BLE001 - can't confirm it, so don't answer
        log.warning("voice_inbound_unconfirmed", connection_id=conn.id, error=type(exc).__name__)
        return False


# ------------------------------------------------------------------ URLs


def _ws(url: str) -> str:
    return ("wss://" if url.startswith("https://") else "ws://") + url.split("://", 1)[1]


def stream_url(provider: str, call_id: str) -> str:
    """The WebSocket a provider streams one call's audio to (token bound to the call)."""
    from app.services.voice import relay

    return _ws(render.public_url(f"/public/voice/stream/{provider}/{call_id}/{relay.ws_token(call_id)}/ws"))


def status_url(conn: VoiceConnection, call_id: str | None = None, attempt: int | None = None) -> str:
    if conn.provider == "exotel":
        return render.public_url(f"/webhooks/voice/exotel/{conn.webhook_token}")
    tail = f"/{call_id}/{attempt}" if call_id else ""
    return render.public_url(f"/webhooks/voice/{conn.provider}/{conn.webhook_token}/status{tail}")


def answer_url(conn: VoiceConnection, call_id: str, attempt: int) -> str:
    """Plivo / Vobiz: fetched when the person answers; replies with the <Stream> to our WebSocket."""
    return render.public_url(f"/public/voice/{conn.provider}/{conn.webhook_token}/answer/{call_id}/{attempt}")


def incoming_url(conn: VoiceConnection) -> str:
    """Where the provider asks what to do with a call to one of the business's numbers."""
    if conn.provider == "exotel":  # set in Exotel's App Bazaar, in a Voicebot applet
        return _ws(render.public_url(f"/public/voice/exotel-in/{conn.webhook_token}/ws"))
    return render.public_url(f"/public/voice/{conn.provider}/{conn.webhook_token}/incoming")


# ------------------------------------------------------------------ output


def _mask(ref: str) -> str:
    return ref if len(ref) <= 8 else f"{ref[:4]}…{ref[-4:]}"


def number_out(db: Session, n: VoiceCallerId) -> dict:
    r = db.scalar(select(VoiceReceptionist).where(VoiceReceptionist.caller_id_id == n.id,
                                                  VoiceReceptionist.status != "lapsed"))
    return {"id": n.id, "number": n.number, "label": n.label, "country": n.country, "kind": n.kind,
            "kind_label": KIND_LABELS.get(n.kind, n.kind), "outbound": n.outbound, "status": n.status,
            "connection_id": n.connection_id,
            "monthly_price": float(n.monthly_price) if n.monthly_price is not None else None,
            "currency": n.currency, "paid_until": n.paid_until, "unpaid": n.renewal_failed_at is not None,
            "inbound": {"id": r.id, "name": r.name, "status": r.status} if r else None}


def out(db: Session, conn: VoiceConnection, show_url: bool = True) -> dict:
    """`inbound_url` carries the connection's secret token: only editors see it, and only Exotel needs it (Twilio
    and Plivo numbers are pointed at Lead Orbit automatically)."""
    nums = list(db.scalars(select(VoiceCallerId).where(VoiceCallerId.connection_id == conn.id)
                           .order_by(VoiceCallerId.number)))
    return {"id": conn.id, "provider": conn.provider, "provider_name": NAMES[conn.provider], "label": conn.label,
            "account": _mask(conn.account_ref), "region": conn.region, "status": conn.status, "error": conn.error,
            "checked_at": conn.checked_at, "created_at": conn.created_at, "managed": conn.managed,
            "kyc_status": conn.kyc_status,
            "inbound_url": incoming_url(conn) if show_url and conn.provider == "exotel" else None,
            "numbers": [number_out(db, n) for n in nums]}


def meta() -> dict:
    return {"providers": [{"key": p, "name": NAMES[p],
                           "fields": [{"key": k, "label": label, "secret": s} for k, label, s in FIELDS[p]],
                           "regions": list(EXOTEL_REGIONS) if p == "exotel" else None} for p in PROVIDERS],
            "kinds": {c: [{"key": k, "label": KIND_LABELS[k]} for k in ks] for c, ks in KINDS.items()},
            "live": settings.voice_live, "price": _price()}


def _price() -> dict:
    from app.services.voice import rules

    out = {}
    for country in ("IN", "US"):
        unit, cur = rules.price_per_minute(country, ai=True)
        out[country] = {"per_minute": unit, "currency": cur}
    return out


def list_all(db: Session, ctx) -> list[dict]:
    ctx.require(Perm.VOICE_READ)
    rows = db.scalars(select(VoiceConnection).where(VoiceConnection.application_id == ctx.application_id)
                      .order_by(VoiceConnection.created_at))
    return [out(db, c, show_url=ctx.has(Perm.VOICE_WRITE)) for c in rows]


def get(db: Session, ctx, conn_id: str) -> VoiceConnection:
    c = db.get(VoiceConnection, conn_id) if conn_id else None
    if c is None or c.application_id != ctx.application_id:
        raise NotFound("Connection not found")
    return c


def _own(db: Session, ctx, conn_id: str) -> VoiceConnection:
    """A connection the business set up itself (Lead Orbit's managed one can't be edited here)."""
    c = get(db, ctx, conn_id)
    if c.managed:
        raise ValidationFailed("Numbers bought in Lead Orbit are managed under Buy a number", code="MANAGED")
    return c


def _number(db: Session, ctx, number_id: str) -> VoiceCallerId:
    n = db.get(VoiceCallerId, number_id) if number_id else None
    if n is None or n.application_id != ctx.application_id or not n.connection_id:
        raise NotFound("Number not found")
    return n


# ------------------------------------------------------------------ connect, check, disconnect


def _clean_creds(provider: str, data: dict) -> dict:
    out = {}
    for key, label, _secret in FIELDS[provider]:
        v = str(data.get(key) or "").strip()
        # Account ids and keys go into the provider's URL paths: letters, digits, '-' and '_' only.
        if not v or len(v) > 200 or any(c.isspace() for c in v) or (not _secret and not ID_RE.fullmatch(v)) \
                or (provider == "twilio" and key == "account_sid" and not v.startswith("AC")):
            raise ValidationFailed(f"Enter your {NAMES[provider]} {label}", code="INVALID_CREDENTIALS",
                                   details={"field": key})
        out[key] = v
    return out


def _check(conn: VoiceConnection, client) -> None:
    """Ask the provider whether the credentials work (live mode only; simulation never calls out)."""
    from app.providers.voice.base import TransientVoiceError
    from app.providers.voice.twilio import ProviderAuthError

    conn.checked_at = utcnow()
    if not settings.voice_live:
        conn.status, conn.error = "active", None
        return
    try:
        client.verify()
    except ProviderAuthError as exc:
        conn.status, conn.error = "error", str(exc)[:500]
    except (TransientVoiceError, ValueError) as exc:
        # A blip at the provider isn't a reason to stop calling: keep the status, say why it wasn't checked.
        raise ValidationFailed(f"{NAMES[conn.provider]} couldn't be reached just now. Try again in a minute.",
                               code="PROVIDER_UNAVAILABLE") from exc
    else:
        conn.status, conn.error = "active", None


def connect(db: Session, ctx, *, provider: str, label: str | None, credentials: dict,
            region: str | None = None) -> VoiceConnection:
    ctx.require(Perm.VOICE_WRITE)
    if provider not in PROVIDERS:
        raise ValidationFailed("Choose Exotel, Plivo or Twilio", code="INVALID_PROVIDER")
    count = len(list(db.scalars(select(VoiceConnection.id).where(
        VoiceConnection.application_id == ctx.application_id, VoiceConnection.managed.is_(False)))))
    if count >= MAX_CONNECTIONS:
        raise ValidationFailed(f"Up to {MAX_CONNECTIONS} provider accounts per workspace", code="LIMIT")
    c = _clean_creds(provider, credentials)
    if provider == "exotel":
        region = region if region in EXOTEL_REGIONS else EXOTEL_REGIONS[0]
    else:
        region = None
    ref = c.get("account_sid") or c.get("auth_id") or ""
    conn = VoiceConnection(organization_id=ctx.organization_id, application_id=ctx.application_id,
                           provider=provider, label=(label or "").strip()[:80] or f"{NAMES[provider]} account",
                           credentials=crypto.encrypt_json(c), account_ref=ref[:80], region=region,
                           webhook_token=secrets.token_urlsafe(32), status="active", created_by_id=ctx.user.id)
    _check(conn, client_for(conn))
    if conn.status != "active":
        raise ValidationFailed(conn.error or f"{NAMES[provider]} didn't accept these details",
                               code="PROVIDER_REJECTED")
    db.add(conn)
    db.flush()
    audit_service.record(db, "voice.provider_connected", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="voice_connection", target_id=conn.id,
                         summary=f"Connected {NAMES[provider]} account {_mask(conn.account_ref)}")
    if settings.voice_live:
        try:
            _import(db, ctx, conn)
        except Exception as exc:  # noqa: BLE001 - numbers can be synced or added by hand later
            log.info("voice_numbers_import_failed", connection_id=conn.id, error=str(exc)[:200])
    return conn


def recheck(db: Session, ctx, conn_id: str) -> VoiceConnection:
    ctx.require(Perm.VOICE_WRITE)
    conn = get(db, ctx, conn_id)
    if conn.managed:
        from app.services.voice import shop

        shop.refresh_kyc(db, conn)
        return conn
    _check(conn, client_for(conn))
    return conn


def update_credentials(db: Session, ctx, conn_id: str, *, label: str | None, credentials: dict | None,
                       region: str | None) -> VoiceConnection:
    """Rename, or paste new credentials (e.g. after rotating the token): checked before they're kept."""
    ctx.require(Perm.VOICE_WRITE)
    conn = _own(db, ctx, conn_id)
    if label is not None:
        conn.label = label.strip()[:80] or conn.label
    if conn.provider == "exotel" and region in EXOTEL_REGIONS:
        conn.region = region
    if credentials:
        c = _clean_creds(conn.provider, credentials)
        if (c.get("account_sid") or c.get("auth_id")) != conn.account_ref:
            raise ValidationFailed("These details are for a different account. Connect it separately.",
                                   code="DIFFERENT_ACCOUNT")
        old = conn.credentials
        conn.credentials = crypto.encrypt_json(c)
        _check(conn, client_for(conn))
        if conn.status != "active":
            conn.credentials = old
            raise ValidationFailed(conn.error or "The provider didn't accept these details", code="PROVIDER_REJECTED")
        audit_service.record(db, "voice.provider_credentials_changed", actor_user_id=ctx.user.id,
                             organization_id=ctx.organization_id, application_id=ctx.application_id,
                             target_type="voice_connection", target_id=conn.id,
                             summary=f"New credentials for {NAMES[conn.provider]} {_mask(conn.account_ref)}")
    return conn


def disconnect(db: Session, ctx, conn_id: str) -> None:
    """Forget the account: its numbers stop calling and answering (calls in progress finish)."""
    ctx.require(Perm.VOICE_WRITE)
    from app.services.voice import receptionist

    conn = _own(db, ctx, conn_id)
    for r in list(db.scalars(select(VoiceReceptionist).join(VoiceCallerId,
                                                            VoiceCallerId.id == VoiceReceptionist.caller_id_id)
                             .where(VoiceCallerId.connection_id == conn.id,
                                    VoiceReceptionist.status != "lapsed"))):
        receptionist.release(db, r, actor_id=ctx.user.id, reason=f"{NAMES[conn.provider]} disconnected")
    audit_service.record(db, "voice.provider_disconnected", actor_user_id=ctx.user.id,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="voice_connection", target_id=conn.id,
                         summary=f"Disconnected {NAMES[conn.provider]} account {_mask(conn.account_ref)}")
    db.delete(conn)
    db.flush()


# ------------------------------------------------------------------ numbers


def _default_kind(country: str) -> str:
    return "exophone" if country == "IN" else "local"


def _add(db: Session, ctx, conn: VoiceConnection, number: str, *, ref: str | None, label: str | None,
         kind: str | None) -> VoiceCallerId | None:
    try:
        parsed = parse_phone(number, "IN" if conn.provider == "exotel" else None)
    except InvalidValue:
        parsed = None
    if parsed is None:
        raise ValidationFailed(f"“{number}” isn't a valid phone number. Use the international format, e.g. "
                               "+918047112233.", code="INVALID_PHONE")
    country = (parsed.country or "").upper()
    if country not in KINDS:
        return None  # only India and US numbers can be used
    if kind and kind not in KINDS[country]:
        raise ValidationFailed("Choose a number type for this country", code="INVALID_KIND")
    existing = db.scalar(select(VoiceCallerId).where(VoiceCallerId.application_id == ctx.application_id,
                                                     VoiceCallerId.number == parsed.e164))
    if existing is not None:
        if existing.connection_id != conn.id and existing.monthly_price is not None:
            raise ValidationFailed("You bought this number in Lead Orbit; it's listed under Buy a number.",
                                   code="NUMBER_BOUGHT_HERE")
        if existing.connection_id != conn.id:
            existing.connection_id, existing.provider = conn.id, conn.provider
        existing.provider_ref = ref or existing.provider_ref
        if existing.status not in ("unpaid", "releasing"):
            existing.status = "active"
        return existing
    total = len(list(db.scalars(select(VoiceCallerId.id).where(VoiceCallerId.application_id == ctx.application_id))))
    if total >= MAX_NUMBERS:
        raise ValidationFailed(f"Up to {MAX_NUMBERS} numbers per workspace", code="LIMIT")
    n = VoiceCallerId(organization_id=ctx.organization_id, application_id=ctx.application_id, number=parsed.e164,
                      label=(label or "").strip()[:80] or None, country=country,
                      kind=kind or _default_kind(country), provider=conn.provider, status="active",
                      attested_by_id=ctx.user.id, attested_at=utcnow(), is_default=False, connection_id=conn.id,
                      provider_ref=(ref or "")[:80] or None, outbound=True)
    db.add(n)
    db.flush()
    return n


def _import(db: Session, ctx, conn: VoiceConnection) -> int:
    found = client_for(conn).list_numbers()
    added = 0
    for row in found:
        try:
            if _add(db, ctx, conn, row["number"], ref=row.get("ref"), label=row.get("label"), kind=None):
                added += 1
        except ValidationFailed:
            continue
    return added


def sync_numbers(db: Session, ctx, conn_id: str) -> dict:
    """Fetch the account's numbers again (new ones are added; nothing is removed)."""
    from app.providers.voice.base import TransientVoiceError
    from app.providers.voice.twilio import ProviderAuthError

    ctx.require(Perm.VOICE_WRITE)
    conn = _own(db, ctx, conn_id)
    if not settings.voice_live:
        return {"added": 0, "note": "Numbers are fetched from your provider when live calling is on."}
    try:
        added = _import(db, ctx, conn)
    except ProviderAuthError as exc:
        raise ValidationFailed(f"{exc} Update the details or check the connection.", code="PROVIDER_REJECTED") from exc
    except (TransientVoiceError, ValueError) as exc:
        raise ValidationFailed(f"{NAMES[conn.provider]} didn't list the numbers. Add them by hand instead.",
                               code="PROVIDER_UNAVAILABLE") from exc
    return {"added": added}


def add_number(db: Session, ctx, conn_id: str, *, number: str, kind: str | None, label: str | None) -> VoiceCallerId:
    ctx.require(Perm.VOICE_WRITE)
    conn = _own(db, ctx, conn_id)
    n = _add(db, ctx, conn, number, ref=None, label=label, kind=kind)
    if n is None:
        raise ValidationFailed("Only Indian and US numbers can be used for now", code="UNSUPPORTED_COUNTRY")
    audit_service.record(db, "voice.number_added", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=ctx.application_id, target_type="voice_caller_id", target_id=n.id,
                         summary=f"Added {n.number} ({NAMES[conn.provider]})")
    return n


def update_number(db: Session, ctx, number_id: str, data: dict) -> VoiceCallerId:
    ctx.require(Perm.VOICE_WRITE)
    n = _number(db, ctx, number_id)
    if data.get("kind"):
        if data["kind"] not in KINDS.get(n.country, ()):
            raise ValidationFailed("Choose a number type for this country", code="INVALID_KIND")
        n.kind = data["kind"]
    if "label" in data:
        n.label = (data.get("label") or "").strip()[:80] or None
    if data.get("outbound") is not None:
        n.outbound = bool(data["outbound"])
    return n


def remove_number(db: Session, ctx, number_id: str) -> None:
    ctx.require(Perm.VOICE_WRITE)
    n = _number(db, ctx, number_id)
    conn = db.get(VoiceConnection, n.connection_id)
    if conn is not None and conn.managed:
        from app.services.voice import shop

        shop.release(db, n, actor_id=ctx.user.id, reason="released by the business")
        return
    for r in db.scalars(select(VoiceReceptionist).where(VoiceReceptionist.caller_id_id == n.id)):
        r.status = "lapsed"
        r.caller_id_id = None
    audit_service.record(db, "voice.number_removed", actor_user_id=ctx.user.id, organization_id=ctx.organization_id,
                         application_id=ctx.application_id, target_type="voice_caller_id", target_id=n.id,
                         summary=f"Removed {n.number}")
    db.delete(n)
    db.flush()


# ------------------------------------------------------------------ inbound set-up at the provider


def configure_inbound(db: Session, n: VoiceCallerId) -> str | None:
    """Point the number's incoming calls at Lead Orbit (Twilio, Plivo). Exotel: the business sets the Voicebot
    applet in App Bazaar itself. Returns a note for the business, or None when done automatically."""
    conn = db.get(VoiceConnection, n.connection_id) if n.connection_id else None
    if conn is None:
        return "This number has no provider account"
    if conn.provider == "exotel":
        return ("In Exotel's App Bazaar, give this number a flow with a Voicebot applet and paste this URL into it: "
                f"{incoming_url(conn)}")
    if not settings.voice_live:
        return None
    from app.providers.voice.base import TransientVoiceError
    from app.providers.voice.twilio import ProviderAuthError

    try:
        client = client_for(conn)
        if conn.provider == "twilio":
            ref = n.provider_ref or next((x["ref"] for x in client.list_numbers() if x["number"] == n.number), None)
            if not ref:
                return "Twilio didn't list this number on the account"
            n.provider_ref = ref
            client.configure_inbound(ref, incoming_url(conn), status_url(conn))
        else:
            conn.provider_app_id = client.ensure_application(conn.provider_app_id, "Lead Orbit AI calls",
                                                             incoming_url(conn), status_url(conn))
            client.configure_inbound(n.provider_ref or n.number, conn.provider_app_id)
    except ProviderAuthError as exc:
        return str(exc)
    except (TransientVoiceError, ValueError) as exc:
        return f"{NAMES[conn.provider]} couldn't be updated: {str(exc)[:200]}"
    return None


# ------------------------------------------------------------------ placing a call


def call_urls(db: Session, caller, pname: str, call_id: str, attempt: int) -> tuple[str | None, dict]:
    """The status callback and the stream (or answer) URL for one outbound call attempt."""
    if pname not in CALL_PROVIDERS or caller is None or not caller.connection_id:
        return None, {}
    conn = db.get(VoiceConnection, caller.connection_id)
    if conn is None:
        return None, {}
    meta = {"stream_url": stream_url(pname, call_id)}
    if pname in PLIVO_LIKE:
        meta["answer_url"] = answer_url(conn, call_id, attempt)
    return status_url(conn, call_id, attempt), meta
