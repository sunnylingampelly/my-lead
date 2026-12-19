"""Cookies shared by the website and the app host (app/core/cookie_domain.py)."""
import asyncio

import pytest

from app.core import cookie_domain
from app.core.config import settings


@pytest.fixture
def shared(monkeypatch):
    monkeypatch.setattr(settings, "COOKIE_DOMAIN", "leadorbit.si")
    monkeypatch.setattr(settings, "COOKIE_SECURE", True)


def test_shared_domain_only_for_its_hosts(shared):
    assert cookie_domain.shared_domain("leadorbit.si") == "leadorbit.si"
    assert cookie_domain.shared_domain("app.leadorbit.si") == "leadorbit.si"
    assert cookie_domain.shared_domain("lead.vashynova.tech") is None
    assert cookie_domain.shared_domain("evilleadorbit.si") is None
    assert cookie_domain.shared_domain("") is None


def test_no_domain_setting_keeps_cookies_host_only(monkeypatch):
    monkeypatch.setattr(settings, "COOKIE_DOMAIN", "")
    assert cookie_domain.shared_domain("app.leadorbit.si") is None


def test_rewrite_adds_domain_and_expires_old_refresh_cookie(shared):
    name = settings.REFRESH_COOKIE_NAME.encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"set-cookie", name + b"=abc; HttpOnly; Max-Age=100; Path=/api/v1/auth; SameSite=strict; Secure"),
        (b"set-cookie", b"sc_oauth=x; Path=/api/v1/outreach; SameSite=lax"),
        (b"set-cookie", b"other=y; Domain=example.com; Path=/"),
    ]
    out = cookie_domain.rewrite(headers, "leadorbit.si")
    cookies = [v for k, v in out if k == b"set-cookie"]
    assert out[0] == (b"content-type", b"application/json")
    assert cookies[0].endswith(b"; Domain=leadorbit.si")
    # The host-only copy from before the split is expired on the same path, without a Domain.
    assert cookies[1].startswith(name + b'=""') and b"Max-Age=0" in cookies[1]
    assert b"Path=/api/v1/auth" in cookies[1] and b"Domain" not in cookies[1] and b"Secure" in cookies[1]
    assert cookies[2] == b"sc_oauth=x; Path=/api/v1/outreach; SameSite=lax; Domain=leadorbit.si"
    # A cookie that already names a domain is left alone.
    assert cookies[3] == b"other=y; Domain=example.com; Path=/"
    assert len(cookies) == 4


def _run(host: str) -> list[tuple[bytes, bytes]]:
    sent: list[dict] = []

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": [(b"set-cookie", b"a=1; Path=/")]})
        await send({"type": "http.response.body", "body": b"ok"})

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request"}

    scope = {"type": "http", "headers": [(b"host", host.encode())]}
    asyncio.run(cookie_domain.SharedCookieDomain(inner)(scope, receive, send))
    assert sent[1]["body"] == b"ok"
    return sent[0]["headers"]


def test_middleware_rewrites_only_matching_hosts(shared):
    assert _run("app.leadorbit.si:443") == [(b"set-cookie", b"a=1; Path=/; Domain=leadorbit.si")]
    assert _run("lead.vashynova.tech") == [(b"set-cookie", b"a=1; Path=/")]
