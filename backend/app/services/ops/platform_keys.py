"""Platform keys managed from the admin console (Admin → Keys).

A super admin can set the provider keys Lead Orbit uses (OpenRouter, payments, voice, Meta, sign-in apps...) without
editing .env.production. How it is kept safe:
* only the keys in REGISTRY can be set here; the ones the server needs to start or to decrypt anything
  (SECRET_KEY, ENCRYPTION_KEY, the database, AWS...) stay in the environment only (SERVER_ONLY);
* values are encrypted with ENCRYPTION_KEY and bound to their name (a copied ciphertext does not decrypt under
  another name), never returned by any API, never logged or audited; only the last 4 characters are kept as a hint;
* changing or removing one needs a super admin with two-factor authentication, their password and a fresh code
  (api/v1/admin.py), is rate limited, written to the audit log (the name only) and emailed to every alert recipient.

A value set here overrides the environment's; removing it falls back to the environment again. Every process
(API, worker) re-reads the table at most every REFRESH_SECONDS, so a change is live everywhere within a minute.
"""
import re
import threading
import time
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import decrypt_json, encrypt_json
from app.core.logging import get_logger
from app.models import PlatformSecret, User
from app.utils.time import utcnow

log = get_logger(__name__)

REFRESH_SECONDS = 30
LOW_CREDIT_USD = 2.0
MAX_LEN = 4096


@dataclass(frozen=True)
class Key:
    name: str
    label: str
    group: str
    help: str = ""
    public: bool = False  # an id, not a secret: shown in full
    pattern: str | None = None  # a loose format check, to catch a value pasted into the wrong box
    test: str | None = None  # how to check it works: "openrouter"


REGISTRY: tuple[Key, ...] = (
    Key("OPENROUTER_API_KEY", "OpenRouter API key", "AI",
        "Every AI feature: the assistant, agents, website chat, AI calls and meeting notes.",
        pattern=r"^sk-or-[A-Za-z0-9_\-]{10,}$", test="openrouter"),
    Key("CASHFREE_CLIENT_ID", "Cashfree client ID", "Payments", public=True),
    Key("CASHFREE_CLIENT_SECRET", "Cashfree client secret", "Payments"),
    Key("RAZORPAY_KEY_ID", "Razorpay key ID", "Payments", public=True, pattern=r"^rzp_(live|test)_[A-Za-z0-9]+$"),
    Key("RAZORPAY_KEY_SECRET", "Razorpay key secret", "Payments"),
    Key("RAZORPAY_WEBHOOK_SECRET", "Razorpay webhook secret", "Payments"),
    Key("STRIPE_SECRET_KEY", "Stripe secret key", "Payments", pattern=r"^(sk|rk)_(live|test)_[A-Za-z0-9]+$"),
    Key("STRIPE_WEBHOOK_SECRET", "Stripe webhook secret", "Payments", pattern=r"^whsec_[A-Za-z0-9]+$"),
    Key("SARVAM_API_KEY", "Sarvam API key", "Calls", "Speech-to-text and voices for AI calls.",
        pattern=r"^[A-Za-z0-9_\-]{16,}$"),
    Key("VOBIZ_AUTH_ID", "Vobiz auth ID", "Calls", "Lead Orbit's Vobiz master account, for numbers bought in the app.",
        pattern=r"^MA_[A-Za-z0-9]{4,40}$"),
    Key("VOBIZ_AUTH_TOKEN", "Vobiz auth token", "Calls", pattern=r"^[A-Za-z0-9_\-]{16,}$"),
    Key("NAMECHEAP_API_USER", "Namecheap API user", "Domains", "Lead Orbit's Namecheap account, for domains bought in the app.",
        public=True, pattern=r"^[A-Za-z0-9_\-.]{2,40}$"),
    Key("NAMECHEAP_API_KEY", "Namecheap API key", "Domains", pattern=r"^[A-Za-z0-9]{16,64}$"),
    Key("NAMECHEAP_CLIENT_IP", "Namecheap whitelisted IP", "Domains", "This server's public IP, whitelisted at Namecheap.",
        public=True, pattern=r"^\d{1,3}(\.\d{1,3}){3}$"),
    Key("META_APP_ID", "Meta app ID", "WhatsApp and Meta", public=True, pattern=r"^\d{5,20}$"),
    Key("META_APP_SECRET", "Meta app secret", "WhatsApp and Meta"),
    Key("META_WEBHOOK_VERIFY_TOKEN", "Meta webhook verify token", "WhatsApp and Meta"),
    Key("MICROSOFT_OAUTH_CLIENT_ID", "Microsoft OAuth client ID", "Sign-in and connected apps", public=True),
    Key("MICROSOFT_OAUTH_CLIENT_SECRET", "Microsoft OAuth client secret", "Sign-in and connected apps"),
    Key("ZOOM_CLIENT_ID", "Zoom client ID", "Sign-in and connected apps", public=True),
    Key("ZOOM_CLIENT_SECRET", "Zoom client secret", "Sign-in and connected apps"),
    Key("SLACK_CLIENT_ID", "Slack client ID", "Sign-in and connected apps", public=True),
    Key("SLACK_CLIENT_SECRET", "Slack client secret", "Sign-in and connected apps"),
    Key("SLACK_SIGNING_SECRET", "Slack signing secret", "Sign-in and connected apps"),
    Key("INBOUND_EMAIL_WEBHOOK_SECRET", "Inbound email webhook secret", "Email"),
    Key("CLOUDFLARE_TURN_KEY_ID", "Cloudflare TURN key ID", "Meetings", public=True),
    Key("CLOUDFLARE_TURN_API_TOKEN", "Cloudflare TURN API token", "Meetings"),
    Key("TURNSTILE_SECRET_KEY", "Cloudflare Turnstile secret key", "Security", "Bot protection on public forms."),
    Key("METRICS_TOKEN", "Metrics token", "Security", "For the Prometheus /metrics endpoint."),
)
BY_NAME = {k.name: k for k in REGISTRY}

# Never settable from the console: the server needs them to start, to sign sessions, to decrypt these very values,
# or to reach its database and backups. A leaked admin session must not be able to change them.
# Also: the SMTP password (it carries the alert emails about key changes, so changing it could silence them), the
# Google sign-in client (who may sign in).
SERVER_ONLY = ("SECRET_KEY", "ENCRYPTION_KEY", "DATABASE_URL", "REDIS_URL", "AWS_ACCESS_KEY_ID",
               "AWS_SECRET_ACCESS_KEY", "SENTRY_DSN", "WEB_PUSH_VAPID_PRIVATE_KEY", "SMTP_PASSWORD",
               "GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET")

_lock = threading.Lock()
_env: dict[str, object] = {}  # the environment's own values, captured before anything was overridden
_overridden: set[str] = set()
_errors: dict[str, str] = {}  # names whose stored value could not be decrypted (ENCRYPTION_KEY changed?)
_loaded = False
_last = 0.0
_gen = 0  # bumped by every change made in this process; a sync that started before it doesn't apply


def _capture_env() -> None:
    if not _env:
        for k in REGISTRY:
            _env[k.name] = getattr(settings, k.name, None)


def _decrypt(row: PlatformSecret) -> str:
    data = decrypt_json(row.value_enc)
    if data.get("n") != row.name or not isinstance(data.get("v"), str):
        raise ValueError("the stored value belongs to another key")
    return data["v"]


def _apply(name: str, value: str | None) -> None:
    """Point settings at the console's value, or back at the environment's (value None)."""
    _capture_env()
    if value is None:
        setattr(settings, name, _env.get(name))
        _overridden.discard(name)
    else:
        setattr(settings, name, value)
        _overridden.add(name)


def sync(db: Session) -> None:
    """Load every console value into settings; keys removed from the console fall back to the environment."""
    global _loaded, _last
    _capture_env()
    started = _gen
    rows = {r.name: r for r in db.scalars(select(PlatformSecret))}
    with _lock:
        if started != _gen:  # changed here while we read: the next sync sees the committed state
            _last = 0.0
            return
        errors: dict[str, str] = {}
        for k in REGISTRY:
            row = rows.get(k.name)
            if row is None:
                if k.name in _overridden:
                    _apply(k.name, None)
                continue
            try:
                _apply(k.name, _decrypt(row))
            except ValueError as exc:
                errors[k.name] = str(exc)
                if k.name in _overridden:
                    _apply(k.name, None)
                log.error("platform_secret_unreadable", name=k.name)
        _errors.clear()
        _errors.update(errors)
        _loaded, _last = True, time.time()


def _sync_now() -> None:
    global _last
    from app.core.database import SessionLocal

    try:
        with SessionLocal() as db:
            sync(db)
    except Exception:  # noqa: BLE001 - e.g. the table does not exist yet during the first migration
        _last = time.time()
        log.warning("platform_secrets_sync_failed", exc_info=True)


def maybe_refresh(background: bool = True) -> None:
    """Called on API requests and before worker tasks: the first call loads at once; later ones at most every
    REFRESH_SECONDS (in a thread on the API, so no request waits for it)."""
    global _last
    if settings.ENVIRONMENT == "test":
        return
    if _loaded and time.time() - _last < REFRESH_SECONDS:
        return
    if not _loaded and _last and time.time() - _last < 5:  # first load running or just failed
        return
    _last = time.time()
    if background:
        threading.Thread(target=_sync_now, daemon=True).start()
    else:
        _sync_now()


def reset_for_tests() -> None:
    global _loaded, _last, _gen
    _env.clear()
    _overridden.clear()
    _errors.clear()
    _loaded, _last, _gen = False, 0.0, 0


# ------------------------------------------------------------------ console


def mask(value: str | None, public: bool = False) -> str | None:
    if not value:
        return None
    if public:
        return value
    return "••••" + value[-4:] if len(value) >= 24 else "set"


def listing(db: Session) -> dict:
    _capture_env()
    rows = {r.name: r for r in db.scalars(select(PlatformSecret))}
    users = {u.id: u.full_name for u in db.scalars(select(User).where(
        User.id.in_([r.updated_by_user_id for r in rows.values() if r.updated_by_user_id])))} if rows else {}
    items = []
    for k in REGISTRY:
        row = rows.get(k.name)
        env_value = _env.get(k.name)
        source = "dashboard" if row else ("env" if env_value else "unset")
        hint = (row.hint if row else mask(str(env_value), k.public) if env_value else None)
        items.append({
            "name": k.name, "label": k.label, "group": k.group, "help": k.help, "public": k.public,
            "testable": bool(k.test), "source": source, "hint": hint, "env_set": bool(env_value),
            "updated_at": row.updated_at.isoformat() if row else None,
            "updated_by": users.get(row.updated_by_user_id) if row else None,
            "error": "This value can't be decrypted: was ENCRYPTION_KEY changed? Set it again."
            if k.name in _errors else None,
        })
    return {"items": items, "server_only": list(SERVER_ONLY), "refresh_seconds": REFRESH_SECONDS}


def clean(name: str, value: str) -> str:
    """Validate a new value; raises ValueError with a message for the person."""
    k = BY_NAME.get(name)
    if k is None:
        raise ValueError("This key can't be set from the console")
    v = (value or "").strip()
    if not v:
        raise ValueError("Enter a value")
    if len(v) > MAX_LEN:
        raise ValueError("That value is too long")
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in v):
        raise ValueError("Keys can't contain spaces or line breaks: check you copied only the key")
    if k.pattern and not re.match(k.pattern, v):
        raise ValueError(f"That doesn't look like a {k.label}: check you pasted the right key")
    return v


def set_value(db: Session, name: str, value: str, actor: User) -> PlatformSecret:
    v = clean(name, value)
    row = db.get(PlatformSecret, name)
    if row is None:
        row = PlatformSecret(name=name, value_enc="", created_at=utcnow())
        db.add(row)
    row.value_enc = encrypt_json({"n": name, "v": v})
    row.hint = (v if len(v) <= 80 else "..." + v[-77:]) if BY_NAME[name].public else mask(v)
    row.updated_by_user_id = actor.id
    row.updated_at = utcnow()
    db.flush()
    global _gen
    with _lock:
        _gen += 1
        _apply(name, v)
        _errors.pop(name, None)
    return row


def remove(db: Session, name: str) -> bool:
    if name not in BY_NAME:
        raise ValueError("This key can't be set from the console")
    row = db.get(PlatformSecret, name)
    if row is None:
        return False
    db.delete(row)
    db.flush()
    global _gen
    with _lock:
        _gen += 1
        _apply(name, None)
        _errors.pop(name, None)
    return True


def notify(name: str, action: str, actor: User) -> None:
    """Email every alert recipient that a platform key changed (never the value)."""
    from app.services.ops import alerts

    k = BY_NAME[name]
    verb = {"set": "changed", "removed": "removed (back to the server's value)"}[action]
    alerts.alert(f"secret:{name}", f"Platform key {verb}: {k.label}",
                 f"{actor.full_name} {verb} the {k.label} ({name}) in Admin → Keys. If this wasn't you or a "
                 "colleague, sign in, set the key again, rotate it at the provider and check the audit log.",
                 rows=[("Key", name), ("By", actor.full_name)], severity="info", force=True)


def _openrouter_balance(key: str) -> float | None:
    """The OpenRouter account's credit left (purchased minus used) in USD, or None when it can't be read."""
    import httpx

    try:
        r = httpx.get(f"{settings.AI_BASE_URL.rstrip('/')}/credits", headers={"Authorization": f"Bearer {key}"},
                      timeout=10.0)
        if r.status_code != 200:
            return None
        data = r.json().get("data") or {}
        return round(float(data["total_credits"]) - float(data["total_usage"]), 4)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        return None


def test(name: str, value: str | None = None) -> dict:
    """Check a key works with its provider: the value given (before saving), or the one in use now."""
    k = BY_NAME.get(name)
    if k is None or not k.test:
        raise ValueError("This key has no automatic test")
    v = value.strip() if value else getattr(settings, name, None)
    if not v:
        return {"ok": False, "message": "No key to test"}
    if k.test == "openrouter":
        import httpx

        try:
            r = httpx.get(f"{settings.AI_BASE_URL.rstrip('/')}/key", headers={"Authorization": f"Bearer {v}"},
                          timeout=10.0)
        except httpx.HTTPError:
            return {"ok": False, "message": "Couldn't reach OpenRouter from the server"}
        if r.status_code == 401:
            return {"ok": False, "message": "OpenRouter rejected this key (wrong, expired or revoked)"}
        if r.status_code != 200:
            return {"ok": False, "message": f"OpenRouter answered {r.status_code}"}
        try:
            data = r.json().get("data") or {}
            left = data.get("limit_remaining")
            left = float(left) if left is not None else None
        except (ValueError, TypeError, AttributeError):
            left = None
        if left is not None and left <= 0:
            return {"ok": False, "message": "The key works but its own spending limit is used up: raise it at openrouter.ai"}
        # The key can be valid while the account behind it has no credit (OpenRouter then answers 402 to every
        # AI call): check the account's balance too.
        balance = _openrouter_balance(v)
        if balance is not None and balance <= 0:
            return {"ok": False, "message": "The key works but the OpenRouter account has no credit left: top up at "
                                            "openrouter.ai/settings/credits"}
        msg = "The key works"
        if balance is not None:
            msg += f": ${balance:,.2f} credit left on the account"
            if balance < LOW_CREDIT_USD:
                msg += " (low: top up soon, or turn on auto top-up)"
        if left is not None:
            msg += f"; ${left:,.2f} left on this key's own limit"
        return {"ok": True, "message": msg}
    raise ValueError("This key has no automatic test")
