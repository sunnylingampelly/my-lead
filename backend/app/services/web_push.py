"""Web push: the important alerts (see email_alerts.ALERT_TYPES) as notifications on people's phones and desktops,
from the installed Lead Orbit app or an open browser, even when the app isn't open.

* A browser subscribes with our VAPID public key (Account > Push notifications on this device) and gives us its
  push service endpoint plus two public keys; we store them in web_push_subscriptions (one row per device).
* Sending follows the Web Push standards without extra libraries: the payload is encrypted for that browser
  (RFC 8291, aes128gcm content coding, RFC 8188) and the request is signed with a VAPID JWT (RFC 8292, ES256).
  Push services only ever see ciphertext.
* Delivery runs in Celery (app.tasks.web_push), after the commit, from email_alerts.deliver: it reuses the email
  alerts' recipients rules and throttling, with its own per-category on/off switches (users.push_alert_prefs).
* A subscription the push service reports as gone (404/410) is deleted; one that keeps failing is deleted after
  MAX_FAILURES consecutive failures. Failures are logged and never reach a request.
"""
import base64
import hashlib
import json
import os
import time
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models.notification import WebPushSubscription
from app.utils.time import utcnow

log = get_logger(__name__)

# Only real browser push services are contacted: the endpoint comes from the client, so it must not be a way to make
# the server call arbitrary URLs. Chrome/Edge (FCM), Firefox (Mozilla autopush), Edge legacy (WNS), Safari (Apple).
PUSH_SERVICE_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", "push.services.mozilla.com",
                      "notify.windows.com", "push.apple.com")
TTL_SECONDS = 12 * 3600  # an alert that couldn't reach a device for 12 hours is stale; the bell still has it
MAX_FAILURES = 10
MAX_DEVICES = 10
_RECORD_SIZE = 4096


class InvalidSubscription(ValueError):
    pass


def configured() -> bool:
    return bool(settings.WEB_PUSH_VAPID_PUBLIC_KEY and settings.WEB_PUSH_VAPID_PRIVATE_KEY and settings.WEB_PUSH_SUBJECT)


def public_key() -> str | None:
    return settings.WEB_PUSH_VAPID_PUBLIC_KEY.strip() if configured() else None


# ------------------------------------------------------------------ encoding and keys


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64url_decode(value: str) -> bytes:
    value = value.strip()
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _raw_public(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def generate_vapid_keys() -> tuple[str, str]:
    """A new key pair as (public, private), base64url: the formats browsers and other web push libraries use."""
    key = ec.generate_private_key(ec.SECP256R1())
    return b64url_encode(_raw_public(key.public_key())), b64url_encode(key.private_numbers().private_value.to_bytes(32, "big"))


@lru_cache(maxsize=4)
def _load_private_key(value: str) -> ec.EllipticCurvePrivateKey:
    """The VAPID private key: base64url of the raw 32-byte key, or a PEM (as some generators write it)."""
    if "BEGIN" in value:
        key = serialization.load_pem_private_key(value.replace("\\n", "\n").encode(), password=None)
        if not isinstance(key, ec.EllipticCurvePrivateKey):
            raise ValueError("WEB_PUSH_VAPID_PRIVATE_KEY is not an EC key")
        return key
    return ec.derive_private_key(int.from_bytes(b64url_decode(value), "big"), ec.SECP256R1())


def validate_subscription(endpoint: str, p256dh: str, auth: str) -> None:
    """Raise InvalidSubscription unless this looks like a real browser push subscription."""
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not any(host == h or host.endswith("." + h) for h in PUSH_SERVICE_HOSTS):
        raise InvalidSubscription("This browser's push service isn't supported.")
    try:
        key = b64url_decode(p256dh)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
        secret = b64url_decode(auth)
    except Exception as exc:  # noqa: BLE001 - any decoding problem means a bad subscription
        raise InvalidSubscription("Invalid push subscription keys.") from exc
    if len(key) != 65 or len(secret) < 16:
        raise InvalidSubscription("Invalid push subscription keys.")


def endpoint_hash(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()


# ------------------------------------------------------------------ payload encryption (RFC 8291) and VAPID (RFC 8292)


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(payload: bytes, p256dh: str, auth: str, *, salt: bytes | None = None,
            sender_key: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """aes128gcm-encode `payload` for the browser holding the subscription's private key (one record)."""
    ua_public_raw = b64url_decode(p256dh)
    ua_public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public_raw)
    sender_key = sender_key or ec.generate_private_key(ec.SECP256R1())
    as_public_raw = _raw_public(sender_key.public_key())
    salt = salt or os.urandom(16)

    shared = sender_key.exchange(ec.ECDH(), ua_public)
    ikm = _hkdf(b64url_decode(auth), shared, b"WebPush: info\x00" + ua_public_raw + as_public_raw, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    if len(payload) + 17 > _RECORD_SIZE:
        raise ValueError("push payload too large")
    ciphertext = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)  # 0x02: padding delimiter of the last record
    header = salt + _RECORD_SIZE.to_bytes(4, "big") + bytes([len(as_public_raw)]) + as_public_raw
    return header + ciphertext


def vapid_authorization(endpoint: str, *, now: float | None = None) -> str:
    parts = urlsplit(endpoint)
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int((now or time.time()) + 12 * 3600),
              "sub": settings.WEB_PUSH_SUBJECT}
    token = jwt.encode(claims, _load_private_key(settings.WEB_PUSH_VAPID_PRIVATE_KEY.strip()), algorithm="ES256")
    return f"vapid t={token}, k={settings.WEB_PUSH_VAPID_PUBLIC_KEY.strip()}"


def _post(endpoint: str, body: bytes, headers: dict[str, str]) -> int:
    """The only network call (tests replace it). Returns the push service's HTTP status."""
    return httpx.post(endpoint, content=body, headers=headers, timeout=10.0).status_code


def send_one(sub: WebPushSubscription, payload: dict, *, topic: str | None = None) -> int:
    body = encrypt(json.dumps(payload, separators=(",", ":")).encode(), sub.p256dh, sub.auth)
    headers = {"Authorization": vapid_authorization(sub.endpoint), "TTL": str(TTL_SECONDS),
               "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "Urgency": "high"}
    if topic:  # replaces an undelivered earlier push about the same thing (max 32 base64url characters)
        headers["Topic"] = topic[:32]
    return _post(sub.endpoint, body, headers)


# ------------------------------------------------------------------ subscriptions


def subscribe(db: Session, user_id: str, *, endpoint: str, p256dh: str, auth: str,
              user_agent: str | None) -> WebPushSubscription:
    """Save this device for the user (validated). A device that was someone else's (shared phone, new sign-in)
    moves to the user who subscribed last."""
    validate_subscription(endpoint, p256dh, auth)
    h = endpoint_hash(endpoint)
    sub = db.scalar(select(WebPushSubscription).where(WebPushSubscription.endpoint_hash == h))
    if sub is None:
        # Keep at most MAX_DEVICES per user: the oldest goes (a reinstalled browser leaves a dead one behind).
        ids = list(db.scalars(select(WebPushSubscription.id).where(WebPushSubscription.user_id == user_id)
                              .order_by(WebPushSubscription.created_at.desc()).offset(MAX_DEVICES - 1)))
        if ids:
            db.execute(delete(WebPushSubscription).where(WebPushSubscription.id.in_(ids)))
        sub = WebPushSubscription(endpoint_hash=h, endpoint=endpoint, user_id=user_id, p256dh=p256dh, auth=auth)
        db.add(sub)
    sub.user_id, sub.p256dh, sub.auth = user_id, p256dh, auth
    sub.user_agent = (user_agent or "")[:255] or None
    sub.failure_count = 0
    return sub


def unsubscribe(db: Session, user_id: str, endpoint: str) -> bool:
    return db.execute(delete(WebPushSubscription).where(
        WebPushSubscription.user_id == user_id,
        WebPushSubscription.endpoint_hash == endpoint_hash(endpoint))).rowcount > 0


def users_with_subscriptions(db: Session, user_ids: set[str]) -> set[str]:
    if not user_ids:
        return set()
    return set(db.scalars(select(WebPushSubscription.user_id).where(WebPushSubscription.user_id.in_(user_ids))))


# ------------------------------------------------------------------ delivery


@dataclass
class Result:
    sent: int = 0
    removed: int = 0
    failed: int = 0


def alert_payload(title: str, body: str | None, link: str | None, *, tag: str, type_: str) -> dict:
    url = link if link and link.startswith("/") and not link.startswith("//") else "/"
    return {"title": title[:160], "body": (body or "")[:300], "url": url, "tag": tag[:64], "type": type_}


def enqueue(user_id: str, payload: dict) -> bool:
    """Send in the background; a broker outage is logged and never breaks the caller."""
    from app.tasks.web_push import send_web_push

    try:
        send_web_push.apply_async(kwargs={"user_id": user_id, "payload": payload})
        return True
    except Exception:  # noqa: BLE001
        log.exception("web_push_enqueue_failed")
        return False


def deliver_to_user(db: Session, user_id: str, payload: dict) -> Result:
    """Push to every device of the user; clean up dead subscriptions. Commits."""
    result = Result()
    if not configured():
        return result
    subs = list(db.scalars(select(WebPushSubscription).where(WebPushSubscription.user_id == user_id)))
    for sub in subs:
        try:
            status = send_one(sub, payload, topic=payload.get("tag"))
        except Exception as exc:  # noqa: BLE001 - network errors, bad keys: count and move on
            log.warning("web_push_error", error=type(exc).__name__)
            status = 0
        if 200 <= status < 300:
            sub.last_success_at, sub.failure_count = utcnow(), 0
            result.sent += 1
        elif status in (404, 410):  # unsubscribed or expired: the push service will never accept it again
            db.delete(sub)
            result.removed += 1
        else:
            sub.failure_count = (sub.failure_count or 0) + 1
            result.failed += 1
            if sub.failure_count >= MAX_FAILURES:  # e.g. the VAPID keys were changed (403 for ever)
                db.delete(sub)
                result.removed += 1
            # Never log the endpoint: it is a capability URL for the device.
            log.info("web_push_rejected", status=status, failures=sub.failure_count)
    db.commit()
    return result
