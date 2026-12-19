"""Share Lead Orbit's cookies between the website and the app.

The public website is on leadorbit.si and the app on app.leadorbit.si. Sign-in and the OAuth flows (Google
sign-in, mailboxes, calendars, Sheets, WhatsApp, Meta lead ads) start on the app's host but come back to
BACKEND_PUBLIC_URL (leadorbit.si), the address registered with Google, Microsoft and Meta. Their cookies
must therefore be readable on both hosts.

With COOKIE_DOMAIN set (e.g. "leadorbit.si"), every cookie set on a response to a request for that domain or
one of its subdomains gets "Domain=leadorbit.si", so leadorbit.si and app.leadorbit.si share it. Requests to
any other host (localhost, an older domain that still serves the app) keep host-only cookies, because a
browser rejects a Domain attribute that doesn't match the host. When the sign-in cookie is set, the older
host-only copy (from before the split) is removed, so there is never two of it.

A pure ASGI middleware: it only edits response headers, so streamed responses (chat replies) pass untouched.
"""
from app.core.config import settings


def _host(scope) -> str:
    for key, value in scope.get("headers") or ():
        if key == b"host":
            return value.decode("latin-1").split(":", 1)[0].strip().lower()
    return ""


def shared_domain(host: str) -> str | None:
    """The cookie domain for a request to `host`, or None to keep cookies host-only."""
    domain = (settings.COOKIE_DOMAIN or "").strip().lstrip(".").lower()
    if not domain or not host:
        return None
    return domain if host == domain or host.endswith("." + domain) else None


def _path(cookie: bytes) -> bytes:
    for part in cookie.split(b";")[1:]:
        key, _, value = part.strip().partition(b"=")
        if key.lower() == b"path":
            return value
    return b"/"


def rewrite(headers: list[tuple[bytes, bytes]], domain: str) -> list[tuple[bytes, bytes]]:
    """Add Domain to every Set-Cookie without one; also expire the host-only copy of the sign-in cookie."""
    refresh = settings.REFRESH_COOKIE_NAME.encode()
    out: list[tuple[bytes, bytes]] = []
    for key, value in headers:
        if key.lower() != b"set-cookie" or b"domain=" in value.lower():
            out.append((key, value))
            continue
        out.append((key, value + b"; Domain=" + domain.encode()))
        if value.split(b"=", 1)[0].strip() == refresh:
            secure = b"; Secure" if settings.COOKIE_SECURE else b""
            out.append((key, refresh + b'=""; expires=Thu, 01 Jan 1970 00:00:00 GMT; Max-Age=0; Path=' + _path(value)
                        + b"; HttpOnly; SameSite=strict" + secure))
    return out


class SharedCookieDomain:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        domain = shared_domain(_host(scope)) if scope["type"] == "http" else None
        if domain is None:
            await self.app(scope, receive, send)
            return

        async def send_shared(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": rewrite(list(message.get("headers") or []), domain)}
            await send(message)

        await self.app(scope, receive, send_shared)
