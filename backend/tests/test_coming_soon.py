"""WhatsApp, Facebook & Instagram lead ads and Messenger & Instagram DMs are "coming soon" until switched on
(WHATSAPP_ENABLED, LEAD_ADS_ENABLED, SOCIAL_DMS_ENABLED): the app is told so, writes are refused and Meta's
webhooks and the lead-ads poll do nothing."""
import hashlib
import hmac
import json

import pytest

from app.core.config import settings
from app.services.lead_sources import facebook


@pytest.fixture(autouse=True)
def _all_off(monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", False)
    monkeypatch.setattr(settings, "LEAD_ADS_ENABLED", False)
    monkeypatch.setattr(settings, "SOCIAL_DMS_ENABLED", False)
    monkeypatch.setattr(settings, "META_APP_SECRET", "test-app-secret")


def _signed(body: bytes) -> dict:
    return {"X-Hub-Signature-256": "sha256=" + hmac.new(b"test-app-secret", body, hashlib.sha256).hexdigest(),
            "Content-Type": "application/json"}


def test_the_app_is_told_which_modules_are_coming_soon(owner, monkeypatch):
    app = owner.get(f"/applications/{owner.app['id']}").json()
    assert app["whatsapp_enabled"] is False
    assert app["lead_ads_enabled"] is False
    assert app["social_dms_enabled"] is False

    monkeypatch.setattr(settings, "LEAD_ADS_ENABLED", True)
    monkeypatch.setattr(settings, "SOCIAL_DMS_ENABLED", True)
    app = owner.get(f"/applications/{owner.app['id']}").json()
    assert app["lead_ads_enabled"] is True and app["social_dms_enabled"] is True


def test_facebook_lead_source_cannot_be_created_while_coming_soon(owner):
    base = f"/apps/{owner.app['id']}/lead-sources"
    r = owner.post(base, json={"name": "Facebook ads", "kind": "facebook"})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "LEAD_ADS_COMING_SOON"
    # every other source still works
    assert owner.post(base, json={"name": "JustDial", "kind": "justdial"}).status_code == 201


def test_existing_facebook_source_is_frozen_but_can_be_disconnected(owner, monkeypatch):
    base = f"/apps/{owner.app['id']}/lead-sources"
    monkeypatch.setattr(settings, "LEAD_ADS_ENABLED", True)
    src = owner.post(base, json={"name": "Facebook ads", "kind": "facebook"}).json()
    fb = f"{base}/{src['id']}/facebook"
    assert owner.post(f"{fb}/connect-test").status_code == 200
    page_id = owner.get(f"{base}/{src['id']}").json()["facebook"]["page_id"]

    monkeypatch.setattr(settings, "LEAD_ADS_ENABLED", False)
    assert owner.post(f"{fb}/test-lead").json()["error"]["code"] == "LEAD_ADS_COMING_SOON"
    assert owner.post(f"{fb}/fetch").json()["error"]["code"] == "LEAD_ADS_COMING_SOON"
    # Meta's leadgen webhook is accepted (Meta must get 200) but takes nothing in
    body = json.dumps({"object": "page", "entry": [{"id": page_id, "time": 1, "changes": [{"field": "leadgen", "value": {
        "leadgen_id": "L1", "page_id": page_id, "form_id": "sim-form-1", "created_time": 1}}]}]}).encode()
    assert owner.client.post("/api/v1/public/meta/webhook", content=body, headers=_signed(body)).status_code == 200
    assert owner.get(f"{base}/{src['id']}").json()["received_count"] == 0
    assert facebook.poll_due() == 0
    # cleaning up is still allowed
    assert owner.delete(fb).status_code == 200


def test_messenger_and_instagram_are_refused_and_left_out_of_the_inbox(owner):
    base = f"/apps/{owner.app['id']}"
    assert owner.post(f"{base}/social/connect-test").json()["error"]["code"] == "SOCIAL_DMS_COMING_SOON"
    assert owner.post(f"{base}/social/connect").json()["error"]["code"] == "SOCIAL_DMS_COMING_SOON"
    counts = owner.get(f"{base}/chat/inbox/items").json()["channel_counts"]
    assert "social" not in counts
    # a DM arriving for some Page is ignored
    body = json.dumps({"object": "page", "entry": [{"id": "123", "time": 1, "messaging": [
        {"sender": {"id": "u1"}, "recipient": {"id": "123"}, "timestamp": 1, "message": {"mid": "m1", "text": "hi"}}]}]}).encode()
    assert owner.client.post("/api/v1/public/meta/webhook", content=body, headers=_signed(body)).status_code == 200


def test_whatsapp_is_refused_while_coming_soon(owner):
    r = owner.post(f"/apps/{owner.app['id']}/whatsapp/connect-test")
    assert r.json()["error"]["code"] == "WHATSAPP_DISABLED"


def test_ai_calls_are_coming_soon_while_switched_off(owner, monkeypatch):
    monkeypatch.setattr(settings, "VOICE_ENABLED", False)
    assert owner.get(f"/applications/{owner.app['id']}").json()["voice_enabled"] is False
    d = owner.get(f"/apps/{owner.app['id']}/dashboard").json()
    assert d["channels"]["voice"]["coming_soon"] is True
    for currency in ("USD", "INR"):
        p = owner.client.get("/api/v1/public/pricing", params={"currency": currency}).json()
        assert p["voice_enabled"] is False and p["channels"]["voice"] is False

    monkeypatch.setattr(settings, "VOICE_ENABLED", True)
    assert owner.get(f"/applications/{owner.app['id']}").json()["voice_enabled"] is True
    assert owner.get(f"/apps/{owner.app['id']}/dashboard").json()["channels"]["voice"]["coming_soon"] is False
