"""Web push: subscriptions API, alert notifications pushed to the user's devices (encrypted, VAPID-signed), and
cleanup of subscriptions the push service has dropped. The network is never touched: web_push._post is replaced."""
import json

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import WebPushSubscription
from app.services import web_push
from app.services.notification_service import notify
from app.services.web_push import b64url_decode, b64url_encode

ENDPOINT = "https://fcm.googleapis.com/fcm/send/device-1"


class Browser:
    """The receiving side of RFC 8291: a key pair and auth secret, able to decrypt what we send."""

    def __init__(self, endpoint: str = ENDPOINT):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.public = self.key.public_key().public_bytes(serialization.Encoding.X962,
                                                         serialization.PublicFormat.UncompressedPoint)
        self.auth = b"0123456789abcdef"
        self.endpoint = endpoint

    def subscription(self) -> dict:
        return {"endpoint": self.endpoint, "expirationTime": None,
                "keys": {"p256dh": b64url_encode(self.public), "auth": b64url_encode(self.auth)}}

    def decrypt(self, body: bytes) -> dict:
        salt, idlen = body[:16], body[20]
        sender_raw = body[21:21 + idlen]
        sender = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender_raw)
        shared = self.key.exchange(ec.ECDH(), sender)
        ikm = web_push._hkdf(self.auth, shared, b"WebPush: info\x00" + self.public + sender_raw, 32)
        cek = web_push._hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
        nonce = web_push._hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
        plain = AESGCM(cek).decrypt(nonce, body[21 + idlen:], None)
        assert plain.endswith(b"\x02")
        return json.loads(plain[:-1])


@pytest.fixture
def vapid(monkeypatch):
    public, private = web_push.generate_vapid_keys()
    monkeypatch.setattr(settings, "WEB_PUSH_VAPID_PUBLIC_KEY", public)
    monkeypatch.setattr(settings, "WEB_PUSH_VAPID_PRIVATE_KEY", private)
    monkeypatch.setattr(settings, "WEB_PUSH_SUBJECT", "mailto:ops@example.com")
    return public


@pytest.fixture
def push_service(monkeypatch):
    """Records every push request; `status` is what the fake push service answers."""

    class Fake:
        status = 201
        calls: list[tuple[str, bytes, dict]] = []

        def __call__(self, endpoint, body, headers):
            self.calls.append((endpoint, body, headers))
            return self.status

    fake = Fake()
    fake.calls = []
    monkeypatch.setattr(web_push, "_post", fake)
    return fake


def _subs(user_id: str) -> list[WebPushSubscription]:
    with SessionLocal() as db:
        return list(db.scalars(select(WebPushSubscription).where(WebPushSubscription.user_id == user_id)))


def _hot_lead(user_id: str, org_id: str, link: str = "/apps/x/audience/contacts/1", type_: str = "crm_hot_lead"):
    with SessionLocal() as db:
        notify(db, user_id, type_=type_, title="Hot lead: Asha scored 80", body="Follow up today", link=link,
               organization_id=org_id)
        db.commit()


def test_rfc8291_example_vector():
    """RFC 8291, appendix A: our encryption produces exactly the published message."""
    sender = ec.derive_private_key(int.from_bytes(b64url_decode("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"),
                                   ec.SECP256R1())
    body = web_push.encrypt(
        b"When I grow up, I want to be a watermelon",
        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "BTBZMqHH6r4Tts7J_aSIgg", salt=b64url_decode("DGv6ra1nlYgDCS1FRnbzlw"), sender_key=sender)
    assert b64url_encode(body) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3"
        "jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_push_status_and_subscribe_unsubscribe(owner, monkeypatch):
    for k in ("WEB_PUSH_VAPID_PUBLIC_KEY", "WEB_PUSH_VAPID_PRIVATE_KEY", "WEB_PUSH_SUBJECT"):
        monkeypatch.setattr(settings, k, None)
    browser = Browser()
    st = owner.get("/users/me/push").json()
    assert st["configured"] is False and st["public_key"] is None
    r = owner.post("/users/me/push/subscriptions", json=browser.subscription())
    assert r.status_code == 422 and r.json()["error"]["code"] == "PUSH_NOT_CONFIGURED", r.text

    public, private = web_push.generate_vapid_keys()
    monkeypatch.setattr(settings, "WEB_PUSH_VAPID_PUBLIC_KEY", public)
    monkeypatch.setattr(settings, "WEB_PUSH_VAPID_PRIVATE_KEY", private)
    monkeypatch.setattr(settings, "WEB_PUSH_SUBJECT", "mailto:ops@example.com")
    st = owner.get("/users/me/push").json()
    assert st["configured"] is True and st["public_key"] == public
    assert {c["key"]: c["enabled"] for c in st["categories"]} == {
        "leads": True, "deals": True, "tasks": True, "chat": True, "privacy": True, "billing": True, "system": True}

    # Only real push services, and real keys.
    bad = {**browser.subscription(), "endpoint": "https://169.254.169.254/latest"}
    assert owner.post("/users/me/push/subscriptions", json=bad).status_code == 422
    bad = {**browser.subscription(), "keys": {"p256dh": "A" * 87, "auth": b64url_encode(browser.auth)}}
    assert owner.post("/users/me/push/subscriptions", json=bad).status_code == 422
    assert owner.post("/users/me/push/subscriptions", json=browser.subscription()).status_code == 201
    assert owner.post("/users/me/push/subscriptions", json=browser.subscription(),
                      headers={"User-Agent": "Mozilla/5.0 (Linux; Android 15) Chrome/140"}).status_code == 201
    subs = _subs(owner.user["id"])
    assert len(subs) == 1 and subs[0].endpoint == ENDPOINT and "Android" in subs[0].user_agent

    # Unauthenticated callers can't subscribe.
    from fastapi.testclient import TestClient

    from app.main import app
    assert TestClient(app).post("/api/v1/users/me/push/subscriptions", json=browser.subscription()).status_code == 401

    r = owner.put("/users/me/push", json={"chat": False})
    assert r.status_code == 200 and {c["key"]: c["enabled"] for c in r.json()["categories"]}["chat"] is False
    assert owner.put("/users/me/push", json={"sms": False}).status_code == 422

    assert owner.post("/users/me/push/unsubscribe", json={"endpoint": ENDPOINT}).status_code == 200
    assert _subs(owner.user["id"]) == []
    assert owner.post("/users/me/push/unsubscribe", json={"endpoint": ENDPOINT}).status_code == 200  # idempotent


def test_alert_notification_is_pushed_to_each_device(owner, vapid, push_service):
    uid, org = owner.user["id"], owner.org["id"]
    phone, laptop = Browser(), Browser("https://updates.push.services.mozilla.com/wpush/v2/abc")
    for b in (phone, laptop):
        assert owner.post("/users/me/push/subscriptions", json=b.subscription()).status_code == 201

    _hot_lead(uid, org)
    calls = {c[0]: c for c in push_service.calls}
    assert len(push_service.calls) == 2 and set(calls) == {phone.endpoint, laptop.endpoint}
    _, body, headers = calls[phone.endpoint]
    assert headers["Content-Encoding"] == "aes128gcm" and int(headers["TTL"]) > 0 and headers["Topic"]
    payload = phone.decrypt(body)
    assert payload == {"title": "Hot lead: Asha scored 80", "body": "Follow up today",
                       "url": "/apps/x/audience/contacts/1", "tag": payload["tag"], "type": "crm_hot_lead"}
    assert laptop.decrypt(calls[laptop.endpoint][1])["title"] == "Hot lead: Asha scored 80"

    # The VAPID JWT is ES256-signed with our key, for the push service's origin.
    auth = headers["Authorization"]
    assert auth.startswith("vapid t=") and auth.endswith(f", k={vapid}")
    token = auth[len("vapid t="):auth.index(",")]
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64url_decode(vapid))
    claims = jwt.decode(token, pub, algorithms=["ES256"], audience="https://fcm.googleapis.com")
    assert claims["sub"] == "mailto:ops@example.com"
    assert all(s.last_success_at is not None for s in _subs(uid))

    # Trivial types stay in the bell; the same lead again is throttled like the email.
    push_service.calls.clear()
    _hot_lead(uid, org, type_="campaign_sent")
    _hot_lead(uid, org)
    assert push_service.calls == []

    # The push category switch is separate from email: leads off for push, email still goes out.
    assert owner.put("/users/me/push", json={"leads": False}).status_code == 200
    _hot_lead(uid, org, link="/apps/x/audience/contacts/2")
    assert push_service.calls == []
    from tests.conftest import mailbox
    assert len([m for m in mailbox("owner@example.com") if "system:alert_crm_hot_lead" in m["tags"]]) == 2

    # Email off and push on still pushes.
    owner.put("/users/me/push", json={"leads": True})
    owner.put("/users/me/email-alerts", json={"leads": False})
    _hot_lead(uid, org, link="/apps/x/audience/contacts/3")
    assert len(push_service.calls) == 2


def test_gone_subscription_is_deleted_and_failures_are_counted(owner, vapid, push_service, monkeypatch):
    uid, org = owner.user["id"], owner.org["id"]
    browser = Browser()
    owner.post("/users/me/push/subscriptions", json=browser.subscription())

    push_service.status = 500
    _hot_lead(uid, org, link="/a")
    assert [s.failure_count for s in _subs(uid)] == [1]

    monkeypatch.setattr(web_push, "MAX_FAILURES", 2)
    _hot_lead(uid, org, link="/b")
    assert _subs(uid) == []  # kept failing: dropped

    owner.post("/users/me/push/subscriptions", json=browser.subscription())
    push_service.status = 410
    _hot_lead(uid, org, link="/c")
    assert _subs(uid) == []

    # A broken push service or network error never breaks the request that notified.
    owner.post("/users/me/push/subscriptions", json=browser.subscription())

    def boom(*_a, **_k):
        raise OSError("network down")

    monkeypatch.setattr(web_push, "_post", boom)
    _hot_lead(uid, org, link="/d")
    assert [s.failure_count for s in _subs(uid)] == [1]


def test_device_moves_to_the_user_who_subscribed_last_and_is_capped(owner, api_factory, vapid, push_service,
                                                                     monkeypatch):
    browser = Browser()
    owner.post("/users/me/push/subscriptions", json=browser.subscription())
    other = api_factory().register("other@example.com")
    assert other.post("/users/me/push/subscriptions", json=browser.subscription()).status_code == 201
    assert _subs(owner.user["id"]) == [] and len(_subs(other.user["id"])) == 1

    monkeypatch.setattr(web_push, "MAX_DEVICES", 2)
    for i in range(3):
        other.post("/users/me/push/subscriptions", json=Browser(f"{ENDPOINT}-{i}").subscription())
    assert len(_subs(other.user["id"])) == 2
