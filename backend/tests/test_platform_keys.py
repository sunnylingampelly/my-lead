"""Admin > Keys: super admins set platform keys (OpenRouter, payments...) from the console. Values are encrypted,
never returned, need 2FA + password + a fresh code, are audited and emailed, and override the environment."""
import json

import pytest
from sqlalchemy import select

from app.cli import main as cli
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.rate_limit import reset_rate_limits
from app.models import AuditLog, PlatformSecret
from app.services.ops import alerts
from app.services.ops import platform_keys as secrets
from tests.conftest import PASSWORD, Api, mailbox
from tests.test_mfa import code_for, enable_mfa

KEY = "sk-or-v1-" + "a1b2c3d4" * 6


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    # monkeypatch restores whatever the console wrote into settings during a test.
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-v1-fromtheenvironment0000")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", None)
    monkeypatch.setattr(settings, "ADMIN_KEYS_REQUIRE_MFA", False)
    monkeypatch.setattr(settings, "OPS_ALERT_EMAILS", ["ops@example.com"])
    secrets.reset_for_tests()
    alerts.reset_for_tests()
    yield
    secrets.reset_for_tests()
    alerts.reset_for_tests()


def root(email: str = "root@example.com") -> Api:
    Api().register(email, "Platform Root")
    assert cli(["grant-admin", email]) == 0
    return Api().login(email)


def item(api: Api, name: str) -> dict:
    return next(i for i in api.get("/admin/keys").json()["items"] if i["name"] == name)


def test_only_super_admins_see_keys_and_values_never_leave(owner, monkeypatch):
    assert owner.get("/admin/keys").status_code == 403
    Api().register("helper@example.com", "Support")
    assert cli(["grant-support", "helper@example.com"]) == 0
    helper = Api().login("helper@example.com")
    assert helper.get("/admin/keys").status_code == 403
    assert helper.put("/admin/keys/OPENROUTER_API_KEY", json={"value": KEY, "password": PASSWORD}).status_code == 403
    monkeypatch.setattr(settings, "METRICS_TOKEN", "short-token-123")  # short values show no characters
    a = root()
    body = a.get("/admin/keys").json()
    assert "SECRET_KEY" in body["server_only"] and "ENCRYPTION_KEY" in body["server_only"]
    assert not any(i["name"] in body["server_only"] for i in body["items"])
    o = item(a, "OPENROUTER_API_KEY")
    assert o["source"] == "env" and o["hint"] == "••••0000" and "fromtheenvironment" not in json.dumps(body)
    assert item(a, "METRICS_TOKEN")["hint"] == "set"


def test_wrong_passwords_lock_the_page_for_that_admin():
    a = root()
    for _ in range(5):
        r = a.put("/admin/keys/OPENROUTER_API_KEY", json={"value": KEY, "password": "wrong-password"},
                  headers={"X-Forwarded-For": f"10.0.0.{_}"})  # a changing IP doesn't help
        assert r.json()["error"]["code"] == "INVALID_PASSWORD"
    r = a.put("/admin/keys/OPENROUTER_API_KEY", json={"value": KEY, "password": PASSWORD})
    assert r.status_code == 429 and r.json()["error"]["code"] == "KEY_AUTH_LOCKED"
    assert settings.OPENROUTER_API_KEY != KEY


def test_set_needs_the_password_then_overrides_the_environment_and_alerts():
    a = root()
    r = a.put("/admin/keys/OPENROUTER_API_KEY", json={"value": KEY, "password": "wrong-password"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID_PASSWORD"
    assert settings.OPENROUTER_API_KEY == "sk-or-v1-fromtheenvironment0000"

    r = a.put("/admin/keys/OPENROUTER_API_KEY", json={"value": f"  {KEY}\n", "password": PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json()["source"] == "dashboard" and r.json()["hint"] == "••••c3d4" and r.json()["updated_by"]
    assert KEY not in r.text
    assert settings.OPENROUTER_API_KEY == KEY  # live in this process at once
    with SessionLocal() as db:
        row = db.get(PlatformSecret, "OPENROUTER_API_KEY")
        assert KEY not in row.value_enc and "a1b2c3d4" not in row.value_enc
        acts = list(db.scalars(select(AuditLog).where(AuditLog.target_type == "platform_key")))
        assert {x.action for x in acts} == {"platform.key_auth_failed", "platform.key_set"}
        assert all(KEY not in json.dumps(x.meta or {}) for x in acts)
    mail = mailbox("ops@example.com")
    assert mail and "OpenRouter API key" in mail[-1]["subject"] and KEY not in json.dumps(mail[-1])

    r = a.post("/admin/keys/OPENROUTER_API_KEY/remove", json={"password": PASSWORD})
    assert r.status_code == 200 and r.json()["source"] == "env"
    assert settings.OPENROUTER_API_KEY == "sk-or-v1-fromtheenvironment0000"


def test_bad_values_and_server_only_keys_are_refused():
    a = root()
    for bad in ("not-an-openrouter-key", "sk-or-v1-abc def ghijklmnop", "x" * 5000):
        r = a.put("/admin/keys/OPENROUTER_API_KEY", json={"value": bad, "password": PASSWORD})
        assert r.status_code == 422, bad
    reset_rate_limits()  # 10 changes a minute per address: this test sends more
    for name in ("SECRET_KEY", "ENCRYPTION_KEY", "DATABASE_URL", "AWS_SECRET_ACCESS_KEY", "SMTP_PASSWORD",
                 "EXOTEL_WEBHOOK_SECRET", "GOOGLE_OAUTH_CLIENT_ID", "NOPE"):
        assert a.put(f"/admin/keys/{name}", json={"value": "x" * 20, "password": PASSWORD}).status_code == 404
    with SessionLocal() as db:
        assert db.scalar(select(PlatformSecret)) is None


def test_ids_show_in_full_secrets_only_their_end():
    a = root()
    r = a.put("/admin/keys/RAZORPAY_KEY_ID", json={"value": "rzp_live_AbCdEf123", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["hint"] == "rzp_live_AbCdEf123"
    assert settings.RAZORPAY_KEY_ID == "rzp_live_AbCdEf123"


def test_two_factor_is_required_and_its_code_checked(monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_KEYS_REQUIRE_MFA", True)
    a = root()
    r = a.put("/admin/keys/OPENROUTER_API_KEY", json={"value": KEY, "password": PASSWORD})
    assert r.status_code == 403 and r.json()["error"]["code"] == "MFA_REQUIRED"
    secret, _ = enable_mfa(a)
    r = a.put("/admin/keys/OPENROUTER_API_KEY", json={"value": KEY, "password": PASSWORD})
    assert r.status_code == 422 and r.json()["error"]["code"] == "MFA_CODE_REQUIRED"
    r = a.put("/admin/keys/OPENROUTER_API_KEY", json={"value": KEY, "password": PASSWORD, "code": "000000"})
    assert r.status_code == 401 and settings.OPENROUTER_API_KEY != KEY
    r = a.put("/admin/keys/OPENROUTER_API_KEY",
              json={"value": KEY, "password": PASSWORD, "code": code_for(secret, "root@example.com")})
    assert r.status_code == 200, r.text
    assert settings.OPENROUTER_API_KEY == KEY


def test_other_processes_pick_changes_up_and_a_moved_ciphertext_is_rejected():
    a = root()
    assert a.put("/admin/keys/OPENROUTER_API_KEY", json={"value": KEY, "password": PASSWORD}).status_code == 200
    secrets.reset_for_tests()  # as a fresh worker process would start: the environment's value...
    settings.OPENROUTER_API_KEY = "sk-or-v1-fromtheenvironment0000"
    with SessionLocal() as db:
        secrets.sync(db)  # ...then the console's
        assert settings.OPENROUTER_API_KEY == KEY
        # A ciphertext copied onto another key's row does not decrypt as that key.
        db.add(PlatformSecret(name="RAZORPAY_KEY_ID", value_enc=db.get(PlatformSecret, "OPENROUTER_API_KEY").value_enc))
        db.commit()
        secrets.sync(db)
    assert settings.RAZORPAY_KEY_ID is None
    assert item(a, "RAZORPAY_KEY_ID")["error"]
    with SessionLocal() as db:
        db.delete(db.get(PlatformSecret, "OPENROUTER_API_KEY"))
        db.commit()
        secrets.sync(db)
    assert settings.OPENROUTER_API_KEY == "sk-or-v1-fromtheenvironment0000"


def test_openrouter_key_test_checks_the_key_and_the_account_credit(monkeypatch):
    import httpx

    calls = []
    balance = {"total_credits": 10, "total_usage": 1.5}

    def fake_get(url, headers, timeout):
        calls.append((url, headers["Authorization"]))
        if headers["Authorization"].endswith("bad"):
            return httpx.Response(401, json={})
        if url.endswith("/credits"):
            return httpx.Response(200, json={"data": balance})
        return httpx.Response(200, json={"data": {"limit_remaining": None}})

    monkeypatch.setattr(httpx, "get", fake_get)
    a = root()
    r = a.post("/admin/keys/OPENROUTER_API_KEY/test", json={"value": "sk-or-v1-bad"}).json()
    assert r["ok"] is False and "rejected" in r["message"]
    r = a.post("/admin/keys/OPENROUTER_API_KEY/test", json={}).json()
    assert r["ok"] is True and "$8.50 credit left" in r["message"]
    assert ("https://openrouter.ai/api/v1/key", "Bearer sk-or-v1-fromtheenvironment0000") in calls
    balance.update(total_usage=10)  # a valid key on an account with no credit: every AI call gets 402
    r = a.post("/admin/keys/OPENROUTER_API_KEY/test", json={}).json()
    assert r["ok"] is False and "no credit left" in r["message"]
    balance.update(total_usage=9)
    assert "low" in a.post("/admin/keys/OPENROUTER_API_KEY/test", json={}).json()["message"]
    assert a.post("/admin/keys/RAZORPAY_KEY_SECRET/test", json={}).status_code == 422
