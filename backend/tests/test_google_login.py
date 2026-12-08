""""Continue with Google" for Lead Orbit accounts. Google is a fake behind httpx.MockTransport
(services/google_login.transport): no test reaches the network or sends real email."""
import base64
import hashlib
import time
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import User, UserSession
from app.services import google_login
from tests.conftest import PASSWORD, Api, mailbox, token_from_last_email
from tests.test_mfa import actions, code_for, enable_mfa

CLIENT_ID = "g-client.apps.googleusercontent.com"
CB = "/api/v1/auth/google/callback"


class FakeGoogle:
    def __init__(self):
        self.n = 0
        self.codes: dict[str, dict] = {}
        self.account = {"sub": "g-1", "email": "gina@example.com", "email_verified": True, "name": "Gina Green"}
        self.token_overrides: dict = {}

    def authorize(self, url: str) -> tuple[str, str]:
        """What Google does after the user picks an account: (code, state)."""
        q = parse_qs(urlparse(url).query)
        assert q["scope"] == ["openid email profile"] and q["code_challenge_method"] == ["S256"]
        assert q["redirect_uri"] == [f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}{CB}"]
        self.n += 1
        code = f"code-{self.n}"
        self.codes[code] = {"challenge": q["code_challenge"][0], "nonce": q["nonce"][0], "account": dict(self.account)}
        return code, q["state"][0]

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url) == google_login.TOKEN
        form = parse_qs(request.content.decode())
        grant = self.codes.pop(form["code"][0], None)
        if grant is None or form["client_secret"] != ["g-secret"]:
            return httpx.Response(400, json={"error": "invalid_grant"})
        verifier = form["code_verifier"][0]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        if challenge != grant["challenge"]:
            return httpx.Response(400, json={"error": "invalid_grant"})
        claims = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "exp": int(time.time()) + 3600,
                  "iat": int(time.time()), "nonce": grant["nonce"], **grant["account"], **self.token_overrides}
        id_token = jwt.encode(claims, "google-signs-with-rsa-not-this-test-key", algorithm="HS256")
        return httpx.Response(200, json={"access_token": "at", "id_token": id_token, "token_type": "Bearer"})


@pytest.fixture
def google(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", CLIENT_ID)
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "g-secret")
    monkeypatch.setattr(settings, "GOOGLE_SIGN_IN_ENABLED", True)
    fake = FakeGoogle()
    monkeypatch.setattr(google_login, "transport", httpx.MockTransport(fake.handler))
    return fake


def sign_in(fake: FakeGoogle, api: Api | None = None, next_path: str | None = None):
    """Run the whole browser flow. Returns (api, the callback redirect Location)."""
    api = api or Api()
    r = api.post("/auth/google/start", json={"next": next_path} if next_path else {})
    assert r.status_code == 200, r.text
    code, state = fake.authorize(r.json()["url"])
    cb = api.client.get(CB, params={"code": code, "state": state}, follow_redirects=False)
    assert cb.status_code == 302
    return api, cb.headers["location"]


def ticket_of(location: str) -> str:
    frag = parse_qs(urlparse(location).fragment)
    assert "google" in frag, location
    return frag["google"][0]


def finish(api: Api, location: str):
    r = api.post("/auth/google/finish", json={"ticket": ticket_of(location)})
    if r.status_code == 200 and "access_token" in r.json():
        api.token = r.json()["access_token"]
        api.user = r.json()["user"]
    return r


def test_providers_reflect_configuration(google, monkeypatch):
    assert Api().get("/auth/providers").json() == {"google": True}
    monkeypatch.setattr(settings, "GOOGLE_SIGN_IN_ENABLED", False)
    assert Api().get("/auth/providers").json() == {"google": False}
    assert Api().post("/auth/google/start", json={}).status_code == 404


def test_new_account_is_created_verified_without_a_password(google):
    api, loc = sign_in(google, next_path="/apps?x=1")
    assert loc.startswith(f"{settings.FRONTEND_URL.rstrip('/')}/login?")
    q = parse_qs(urlparse(loc).query)
    assert q["next"] == ["/apps?x=1"] and q["new"] == ["1"]
    r = finish(api, loc)
    assert r.status_code == 200, r.text
    u = r.json()["user"]
    assert u["email"] == "gina@example.com" and u["full_name"] == "Gina Green"
    assert u["email_verified"] is True and u["has_password"] is False and u["google_linked"] is True
    assert settings.REFRESH_COOKIE_NAME in r.headers.get("set-cookie", "")
    assert any("Welcome" in m["subject"] or "welcome" in m["subject"].lower() for m in mailbox("gina@example.com"))
    # The ticket works once only: the browser cookie is gone.
    again = api.post("/auth/google/finish", json={"ticket": ticket_of(loc)})
    assert again.status_code == 401
    # A second Google sign-in finds the same account by its Google id.
    api2, loc2 = sign_in(google)
    assert "new" not in parse_qs(urlparse(loc2).query)
    assert finish(api2, loc2).json()["user"]["id"] == u["id"]
    assert "user.registered" in actions("gina@example.com")
    # No password yet: password sign-in explains, and changing the password needs one set first.
    bad = Api().post("/auth/login", json={"email": "gina@example.com", "password": "whatever-123"})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "GOOGLE_ACCOUNT"
    ch = api.post("/users/me/password", json={"current_password": "x", "new_password": "N3wPassword99"})
    assert ch.status_code == 400 and ch.json()["error"]["code"] == "PASSWORD_NOT_SET"
    # Setting one through the reset email turns password sign-in on.
    Api().post("/auth/forgot-password", json={"email": "gina@example.com"})
    tok = token_from_last_email("gina@example.com", "/reset-password")
    assert Api().post("/auth/reset-password", json={"token": tok, "new_password": "N3wPassword99"}).status_code == 200
    assert Api().login("gina@example.com", "N3wPassword99").user["has_password"] is True


def test_existing_verified_account_is_linked_and_keeps_its_password(google):
    owner = Api().register("gina@example.com", "Gina")
    api, loc = sign_in(google)
    r = finish(api, loc)
    assert r.status_code == 200 and r.json()["user"]["id"] == owner.user["id"]
    assert r.json()["user"]["has_password"] is True and r.json()["user"]["google_linked"] is True
    assert any("Google sign-in was linked" in m["subject"] for m in mailbox("gina@example.com"))
    assert owner.get("/organizations").status_code == 200  # the existing session was not ended
    Api().login("gina@example.com")
    assert "user.google_linked" in actions("gina@example.com")


def test_unverified_account_loses_what_a_squatter_set(google):
    squatter = Api().register("gina@example.com", "Not Gina", verify=False)
    api, loc = sign_in(google)
    r = finish(api, loc)
    assert r.status_code == 200
    u = r.json()["user"]
    assert u["id"] == squatter.user["id"] and u["email_verified"] is True and u["has_password"] is False
    # The squatter's password and session no longer work.
    assert Api().post("/auth/login", json={"email": "gina@example.com", "password": PASSWORD}).status_code == 401
    assert squatter.client.post("/api/v1/auth/refresh").status_code == 401
    with SessionLocal() as db:
        revoked = db.scalars(select(UserSession.revoked_reason).where(UserSession.user_id == u["id"])).all()
    assert "google_link_unverified" in revoked


def test_two_step_verification_still_applies(google):
    owner = Api().register("gina@example.com", "Gina")
    secret, _ = enable_mfa(owner)
    api, loc = sign_in(google)
    r = finish(api, loc)
    assert r.status_code == 200 and r.json()["mfa_required"] is True
    assert settings.REFRESH_COOKIE_NAME not in r.headers.get("set-cookie", "")
    done = api.post("/auth/login/mfa", json={"mfa_token": r.json()["mfa_token"],
                                             "code": code_for(secret, "gina@example.com")})
    assert done.status_code == 200 and done.json()["user"]["id"] == owner.user["id"]


def test_state_must_come_from_this_browser(google):
    a = Api()
    code, state = google.authorize(a.post("/auth/google/start", json={}).json()["url"])
    other = Api()  # no cookie: a link started elsewhere, or a forged callback
    cb = other.client.get(CB, params={"code": code, "state": state}, follow_redirects=False)
    assert "google_error=invalid_state" in cb.headers["location"]
    forged = jwt.encode({"typ": "google_signin", "bh": "x", "exp": int(time.time()) + 60}, "a-wrong-key-that-is-long-enough-0123", algorithm="HS256")
    cb = a.client.get(CB, params={"code": code, "state": forged}, follow_redirects=False)
    assert "google_error=invalid_state" in cb.headers["location"]
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.email == "gina@example.com")) is None


def test_ticket_needs_the_same_browser(google):
    _, loc = sign_in(google)
    stranger = Api()
    r = stranger.post("/auth/google/finish", json={"ticket": ticket_of(loc)})
    assert r.status_code == 401 and r.json()["error"]["code"] == "GOOGLE_TICKET_INVALID"


def test_rejected_id_tokens(google):
    google.token_overrides = {"nonce": "replayed"}
    _, loc = sign_in(google)
    assert "google_error=error" in loc
    google.token_overrides = {"aud": "someone-elses-client"}
    _, loc = sign_in(google)
    assert "google_error=error" in loc
    google.token_overrides = {"email_verified": False}
    _, loc = sign_in(google)
    assert "google_error=unverified_email" in loc
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.email == "gina@example.com")) is None


def test_cancel_suspended_and_other_google_account(google):
    a = Api()
    _, state = google.authorize(a.post("/auth/google/start", json={}).json()["url"])
    cb = a.client.get(CB, params={"error": "access_denied", "state": state}, follow_redirects=False)
    assert "google_error=cancelled" in cb.headers["location"]

    api, loc = sign_in(google)
    uid = finish(api, loc).json()["user"]["id"]
    with SessionLocal() as db:
        db.get(User, uid).is_active = False
        db.commit()
    _, loc = sign_in(google)
    assert "google_error=suspended" in loc
    with SessionLocal() as db:
        db.get(User, uid).is_active = True
        db.commit()
    google.account = {**google.account, "sub": "g-2"}  # a different Google account with the same address
    _, loc = sign_in(google)
    assert "google_error=other_google" in loc


def test_next_is_only_ever_our_own_path(google):
    for bad in ("//evil.example", "https://evil.example/x", "/\\evil.example", "javascript:alert(1)"):
        _, loc = sign_in(google, next_path=bad)
        assert urlparse(loc).netloc == urlparse(settings.FRONTEND_URL).netloc
        assert "next" not in parse_qs(urlparse(loc).query)
