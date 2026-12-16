"""Messenger and Instagram DMs in the unified inbox: a test Page, Meta's signed messaging webhook (messages, echoes,
receipts, dedupe, routing by Page / Instagram id), the 24-hour / 7-day reply rules, contacts from shared details,
permissions, erasure, and the real Graph API flow (mocked)."""
import hashlib
import hmac
import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.crypto import encrypt_str
from app.core.database import SessionLocal
from app.models import Contact
from app.models.social import SocialAccount, SocialConversation, SocialMessage
from app.providers.whatsapp import client as meta_http
from app.utils.time import utcnow


@pytest.fixture(autouse=True)
def _meta_secret(monkeypatch):
    monkeypatch.setattr(settings, "META_APP_SECRET", "test-app-secret")
    monkeypatch.setattr(settings, "SOCIAL_DMS_ENABLED", True)
    yield
    meta_http.transport = None


@pytest.fixture
def sp(owner):
    owner.base = f"/apps/{owner.app['id']}"
    owner.s = f"{owner.base}/social"
    owner.inbox = f"{owner.base}/chat/inbox"
    return owner


def signed(body: bytes) -> dict:
    return {"X-Hub-Signature-256": "sha256=" + hmac.new(b"test-app-secret", body, hashlib.sha256).hexdigest(),
            "Content-Type": "application/json"}


def hook(a, obj: str, entry_id: str, events: list[dict]) -> None:
    body = json.dumps({"object": obj, "entry": [{"id": entry_id, "time": 1, "messaging": events}]}).encode()
    r = a.client.post("/api/v1/public/meta/webhook", content=body, headers=signed(body))
    assert r.status_code == 200, r.text


def msg(sender: str, recipient: str, mid: str, text: str | None = None, **extra) -> dict:
    m = {"mid": mid, **({"text": text} if text else {}), **extra}
    return {"sender": {"id": sender}, "recipient": {"id": recipient}, "timestamp": int(utcnow().timestamp() * 1000),
            "message": m}


def connect_test(a) -> dict:
    r = a.post(f"{a.s}/connect-test")
    assert r.status_code == 200, r.text
    acc = r.json()["accounts"][0]
    assert acc["simulated"] and acc["status"] == "connected"
    return acc


def social_items(a, **params) -> dict:
    r = a.get(f"{a.inbox}/items", params={"channel": "social", **params})
    assert r.status_code == 200, r.text
    return r.json()


def test_test_page_simulate_reply_and_inbox(sp):
    a = sp
    ov = a.get(a.s).json()
    assert not ov["live"] and ov["accounts"] == [] and ov["webhook_url"].endswith("/public/meta/webhook")
    assert a.post(f"{a.s}/connect").json()["error"]["code"] == "META_NOT_CONFIGURED"
    acc = connect_test(a)
    assert len(a.post(f"{a.s}/connect-test").json()["accounts"]) == 1  # one test Page per application

    r = a.post(f"{a.s}/accounts/{acc['id']}/simulate", json={"channel": "instagram", "text": "Price of the sofa?"})
    assert r.status_code == 200, r.text
    cid = r.json()["conversation_id"]
    page = social_items(a)
    assert page["total"] == 1 and page["counts"]["open"] == 1 and page["channel_counts"]["social"] == 1
    item = page["items"][0]
    assert item["social_channel"] == "instagram" and item["unread"] == 1 and item["preview"] == "Price of the sofa?"
    assert a.get(f"{a.inbox}/items").json()["total"] == 1  # "All" includes social

    d = a.get(f"{a.inbox}/social/{cid}").json()
    assert d["reply_mode"] == "open" and d["blocked"] is None and d["contact"] is None and d["can_reply"]
    out = a.post(f"{a.inbox}/social/{cid}/messages", json={"body": "₹18,000 with delivery"})
    assert out.status_code == 201 and out.json()["status"] == "sent" and out.json()["tag"] is None
    d = a.get(f"{a.inbox}/social/{cid}").json()
    assert [m["direction"] for m in d["messages"]] == ["in", "out"] and d["assignee"] is not None

    # Sharing an email in a message makes the person a contact (Instagram source).
    a.post(f"{a.s}/accounts/{acc['id']}/simulate", json={"conversation_id": cid, "text": "Mail me at riya@example.com"})
    d = a.get(f"{a.inbox}/social/{cid}").json()
    assert d["contact"] and d["contact"]["email"] == "riya@example.com"
    with SessionLocal() as db:
        c = db.get(Contact, d["contact"]["id"])
        assert c.source == "Instagram" and c.lifecycle_stage == "lead"

    assert a.post(f"{a.inbox}/social/{cid}/read").status_code == 204
    assert a.post(f"{a.inbox}/social/{cid}/close").json()["status"] == "closed"
    assert social_items(a)["total"] == 0 and social_items(a, filter="closed")["total"] == 1
    assert a.post(f"{a.inbox}/social/{cid}/reopen").json()["status"] == "open"

    # Turning a channel off for the Page: its messages are no longer taken in.
    a.patch(f"{a.s}/accounts/{acc['id']}", json={"instagram_enabled": False})
    r = a.post(f"{a.s}/accounts/{acc['id']}/simulate", json={"channel": "instagram", "text": "hello?"})
    assert r.json()["error"]["code"] == "CHANNEL_OFF"


def test_save_contact_and_failed_send(sp):
    a = sp
    acc = connect_test(a)
    cid = a.post(f"{a.s}/accounts/{acc['id']}/simulate", json={"text": "Hi", "name": "Arjun"}).json()["conversation_id"]
    assert a.post(f"{a.inbox}/social/{cid}/contact", json={}).json()["error"]["code"] == "INVALID_CONTACT"
    d = a.post(f"{a.inbox}/social/{cid}/contact", json={"phone": "+919812345678"}).json()
    assert d["contact"]["phone"] == "+919812345678" and d["contact"]["name"] == "Arjun"
    with SessionLocal() as db:
        conv = db.get(SocialConversation, cid)
        conv.external_user_id = "sim-user-001111"  # the test Page refuses people ending in 1111
        db.commit()
    r = a.post(f"{a.inbox}/social/{cid}/messages", json={"body": "Hello"})
    assert r.status_code == 201 and r.json()["status"] == "failed" and "1111" in r.json()["error"]


def test_signed_webhook_messages_echoes_receipts_and_routing(sp):
    a = sp
    acc = connect_test(a)
    page, ig = acc["page_id"], acc["ig_user_id"]
    hook(a, "page", page, [msg("psid-1", page, "m-1", "Is this available?")])
    hook(a, "page", page, [msg("psid-1", page, "m-1", "Is this available?")])  # Meta retries: stored once
    with SessionLocal() as db:
        conv = db.scalar(select(SocialConversation).where(SocialConversation.external_user_id == "psid-1"))
        assert conv.channel == "messenger" and conv.unread == 1
        assert len(list(db.scalars(select(SocialMessage).where(SocialMessage.conversation_id == conv.id)))) == 1

    # An answer sent from Meta Business Suite comes back as an echo: shown as ours, not unread.
    hook(a, "page", page, [msg(page, "psid-1", "m-2", "Yes, it is!", is_echo=True)])
    # Our reply through Lead Orbit, then Meta's delivery and read receipts.
    sent = a.post(f"{a.inbox}/social/{conv.id}/messages", json={"body": "Want to visit?"}).json()
    with SessionLocal() as db:
        mid = db.get(SocialMessage, sent["id"]).external_id
    hook(a, "page", page, [{"sender": {"id": "psid-1"}, "recipient": {"id": page},
                            "delivery": {"mids": [mid], "watermark": 1}}])
    d = a.get(f"{a.inbox}/social/{conv.id}").json()
    assert [(m["direction"], m["status"]) for m in d["messages"]] == [("in", "received"), ("out", "sent"),
                                                                      ("out", "delivered")]
    hook(a, "page", page, [{"sender": {"id": "psid-1"}, "recipient": {"id": page},
                            "read": {"watermark": int((utcnow() + timedelta(seconds=5)).timestamp() * 1000)}}])
    assert [m["status"] for m in a.get(f"{a.inbox}/social/{conv.id}").json()["messages"]][1:] == ["read", "read"]

    # Instagram is routed by the Instagram account id; unknown Pages are ignored.
    hook(a, "instagram", ig, [msg("igsid-9", ig, "ig-1", "hey")])
    hook(a, "page", "someone-elses-page", [msg("psid-x", "someone-elses-page", "m-x", "hi")])
    # Files from anywhere but Meta's CDN are never downloaded.
    hook(a, "page", page, [msg("psid-2", page, "m-3", attachments=[{"type": "image", "payload": {
        "url": "http://169.254.169.254/latest/meta-data"}}])])
    items = social_items(a)["items"]
    assert sorted(i["social_channel"] for i in items) == ["instagram", "messenger"]

    # Disconnected: nothing more comes in.
    a.delete(f"{a.s}/accounts/{acc['id']}")
    hook(a, "page", page, [msg("psid-3", page, "m-4", "anyone?")])
    assert social_items(a)["total"] == 2
    d = a.get(f"{a.inbox}/social/{conv.id}").json()
    assert d["blocked"]["code"] == "DISCONNECTED"


def test_reply_window_human_agent_and_closed(sp):
    a = sp
    acc = connect_test(a)
    cid = a.post(f"{a.s}/accounts/{acc['id']}/simulate", json={"text": "Hi"}).json()["conversation_id"]
    with SessionLocal() as db:
        db.get(SocialConversation, cid).last_inbound_at = utcnow() - timedelta(days=3)
        db.commit()
    d = a.get(f"{a.inbox}/social/{cid}").json()
    assert d["reply_mode"] == "human_agent" and d["blocked"] is None
    r = a.post(f"{a.inbox}/social/{cid}/messages", json={"body": "Sorry for the late reply"})
    assert r.json()["tag"] == "HUMAN_AGENT" and r.json()["status"] == "sent"
    with SessionLocal() as db:
        db.get(SocialConversation, cid).last_inbound_at = utcnow() - timedelta(days=8)
        db.commit()
    assert a.get(f"{a.inbox}/social/{cid}").json()["blocked"]["code"] == "WINDOW_CLOSED"
    assert a.post(f"{a.inbox}/social/{cid}/messages", json={"body": "x"}).json()["error"]["code"] == "WINDOW_CLOSED"


def test_permissions_and_tenancy(sp, api_factory):
    from tests.conftest import invite_and_join

    a = sp
    acc = connect_test(a)
    cid = a.post(f"{a.s}/accounts/{acc['id']}/simulate", json={"text": "Hi"}).json()["conversation_id"]
    other = api_factory().register("other@example.com")
    other.org = other.create_org("Other")
    other.app = other.create_app(other.org["id"])
    ob = f"/apps/{other.app['id']}"
    assert other.get(f"{ob}/chat/inbox/social/{cid}").status_code == 404
    assert other.delete(f"{ob}/social/accounts/{acc['id']}").status_code == 404
    assert other.get(f"{ob}/chat/inbox/items", params={"channel": "social"}).json()["total"] == 0
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [a.app["id"]])
    assert viewer.post(f"{a.s}/connect-test").status_code == 403
    assert viewer.post(f"{a.inbox}/social/{cid}/messages", json={"body": "hi"}).status_code == 403
    # A sales rep sees only conversations assigned to them (or with contacts they can see).
    rep = invite_and_join(a, "rep@example.com", "sales_rep", [a.app["id"]])
    assert rep.get(f"{a.inbox}/social/{cid}").status_code == 404
    assert rep.get(f"{a.inbox}/items", params={"channel": "social"}).json()["total"] == 0


def test_callback_rejects_a_bad_state(sp):
    r = sp.client.get("/api/v1/integrations/meta-social/callback", params={"code": "x", "state": "nope"},
                      follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].endswith("?social=invalid_state")


def test_erasure_removes_social_conversations(sp):
    a = sp
    acc = connect_test(a)
    cid = a.post(f"{a.s}/accounts/{acc['id']}/simulate",
                 json={"text": "I'm meera@example.com"}).json()["conversation_id"]
    contact_id = a.get(f"{a.inbox}/social/{cid}").json()["contact"]["id"]
    exp = a.post(f"{a.base}/contacts/{contact_id}/export")
    if exp.status_code == 200:
        assert exp.json()["messages"]["messenger_instagram"][0]["messages"][0]["body"] == "I'm meera@example.com"
    r = a.post(f"{a.base}/contacts/{contact_id}/erase", json={"confirm": "ERASE"})
    assert r.status_code == 200, r.text
    assert r.json()["details"]["social_conversations"] == 1
    with SessionLocal() as db:
        assert db.scalar(select(SocialConversation)) is None and db.scalar(select(SocialMessage)) is None


def test_real_page_flow_with_mocked_meta(sp, monkeypatch):
    """Choose a Page after Facebook Login, subscribe it, take a webhook message (name and photo fetched from Meta),
    and reply through the Graph API."""
    a = sp
    monkeypatch.setattr(settings, "SOCIAL_DMS_MODE", "live")
    monkeypatch.setattr(settings, "META_APP_ID", "123")
    calls: list[tuple[str, str]] = []
    sent: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.host + req.url.path))
        assert "access_token" not in str(req.url)  # tokens never go in a URL
        p = req.url.path
        if req.url.host == "scontent.xx.fbcdn.net":
            assert "authorization" not in req.headers  # no token is sent to the CDN
            return httpx.Response(200, content=b"\x89PNG fake", headers={"content-type": "image/png"})
        if p.endswith("/subscribed_apps"):
            return httpx.Response(200, json={"success": True})
        if p.endswith("/777/messages"):
            assert req.headers["authorization"] == "Bearer PAGE-TOKEN"
            sent.append(json.loads(req.content))
            return httpx.Response(200, json={"recipient_id": "psid-5", "message_id": "m-out-1"})
        if p.endswith("/psid-5"):
            return httpx.Response(200, json={"first_name": "Kavya", "last_name": "Rao"})
        return httpx.Response(404, json={"error": {"message": "unexpected", "code": 100}})

    meta_http.transport = httpx.MockTransport(handler)
    with SessionLocal() as db:
        from app.models import Application

        app_row = db.get(Application, a.app["id"])
        db.add(SocialAccount(organization_id=app_row.organization_id, application_id=app_row.id, status="pending",
                             pending_pages_encrypted=encrypt_str(json.dumps([{
                                 "id": "777", "name": "Sharma Interiors", "access_token": "PAGE-TOKEN",
                                 "ig_user_id": "17841", "ig_username": "sharma.interiors"}])),
                             pending_expires_at=utcnow() + timedelta(minutes=10)))
        # An older connection (another Page) that still lists the Instagram account, which has since moved.
        stale = SocialAccount(organization_id=app_row.organization_id, application_id=app_row.id, page_id="555",
                              page_name="Old Page", ig_user_id="17841", status="connected", simulated=True)
        db.add(stale)
        db.commit()
        stale_id = stale.id
    assert a.get(a.s).json()["choosing_page"]
    pages = a.get(f"{a.s}/pages").json()
    assert pages == [{"id": "777", "name": "Sharma Interiors", "ig_username": "sharma.interiors", "in_use": False}]
    r = a.post(f"{a.s}/page", json={"page_id": "777"})
    assert r.status_code == 200, r.text
    acc = next(x for x in r.json()["accounts"] if x["page_id"] == "777")
    assert acc["ig_username"] == "sharma.interiors" and not acc["simulated"] and not r.json()["choosing_page"]
    assert ("POST", "graph.facebook.com/v23.0/777/subscribed_apps") in calls
    with SessionLocal() as db:
        assert db.get(SocialAccount, stale_id).ig_user_id is None  # Instagram DMs now go to the new Page
    assert a.post(f"{a.s}/connect-test").json()["error"]["code"] == "LIVE_MODE"

    hook(a, "page", "777", [msg("psid-5", "777", "m-in-1", "Photo of the sofa", attachments=[
        {"type": "image", "payload": {"url": "https://scontent.xx.fbcdn.net/v/t1/abc.png?oh=1"}}])])
    item = social_items(a)["items"][0]
    assert item["name"] == "Kavya Rao"
    d = a.get(f"{a.inbox}/social/{item['id']}").json()
    m = d["messages"][0]
    assert m["attachments"] == [{"index": 0, "type": "image", "mime_type": "image/png"}]
    f = a.get(f"{a.inbox}/social/messages/{m['id']}/attachments/0")
    assert f.status_code == 200 and f.content.startswith(b"\x89PNG")
    assert f.headers["x-content-type-options"] == "nosniff"

    out = a.post(f"{a.inbox}/social/{item['id']}/messages", json={"body": "It's ₹42,000"}).json()
    assert out["status"] == "sent"
    assert sent == [{"recipient": {"id": "psid-5"}, "message": {"text": "It's ₹42,000"}, "messaging_type": "RESPONSE"}]


def test_typed_details_never_link_an_existing_contact_and_erasure_clears_raw_callbacks(sp):
    """A stranger who types a customer's email is not attached to that customer's record; a team member links it.
    Erasing the contact also blanks Meta's raw callbacks for that person."""
    from app.models import WebhookEvent

    a = sp
    acc = connect_test(a)
    page = acc["page_id"]
    r = a.post(f"{a.base}/contacts", json={"first_name": "Asha", "email": "asha@example.com"})
    assert r.status_code == 201, r.text
    asha = r.json()["id"]
    hook(a, "page", page, [msg("psid-asha", page, "m-a1", "Hi, I'm asha@example.com")])
    with SessionLocal() as db:
        conv = db.scalar(select(SocialConversation).where(SocialConversation.external_user_id == "psid-asha"))
        assert conv.contact_id is None
    # The team confirms it really is Asha.
    r = a.post(f"{a.inbox}/social/{conv.id}/contact", json={"email": "asha@example.com"})
    assert r.status_code == 200, r.text
    assert a.get(f"{a.inbox}/social/{conv.id}").json()["contact"]["id"] == asha
    hook(a, "page", page, [msg("psid-asha", page, "m-a2", "Can you call me tomorrow?")])

    r = a.post(f"{a.base}/contacts/{asha}/erase", json={"confirm": "ERASE"})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        left = [w.payload for w in db.scalars(select(WebhookEvent).where(WebhookEvent.provider == "meta"))]
        assert left and all("psid-asha" not in json.dumps(p) for p in left)



def test_callback_from_another_browser_does_not_use_up_the_sign_in(sp, monkeypatch):
    """A leaked Facebook Login link opened elsewhere (no browser cookie) can't cancel the real sign-in."""
    from urllib.parse import parse_qs, urlparse

    from app.models import CalendarOAuthState

    monkeypatch.setattr(settings, "SOCIAL_DMS_MODE", "live")
    monkeypatch.setattr(settings, "META_APP_ID", "123")
    r = sp.post(f"{sp.s}/connect")
    assert r.status_code == 200, r.text
    state = parse_qs(urlparse(r.json()["url"]).query)["state"][0]
    jar = dict(sp.client.cookies)
    sp.client.cookies.clear()
    r = sp.client.get("/api/v1/integrations/meta-social/callback", params={"error": "access_denied", "state": state},
                      follow_redirects=False)
    assert r.headers["location"].endswith("?social=invalid_state")
    with SessionLocal() as db:
        assert db.scalar(select(CalendarOAuthState.id)) is not None  # still usable by the right browser
    for k, v in jar.items():
        sp.client.cookies.set(k, v)
