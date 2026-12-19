"""Connecting a mailbox, a calendar or Google Sheets from an agency's own address.

Google, Microsoft and Zoom send the browser back to Lead Orbit's address (the redirect URI registered with them),
where the cookie that ties the flow to the browser that started it isn't sent: that cookie was set on the agency's
address. So a flow started on an agency's address names that address in its signed state ("rh"), and Lead Orbit's
callback doesn't finish it: it forwards the browser, with the state and the encrypted one-time code, to the same
integration's /oauth/finish on the agency's address. There the cookie is sent and the usual checks run (state,
single-use nonce, browser cookie, live login session, permissions); the person lands back on the agency's address.

Nothing is weakened: the code is useless without the PKCE verifier, which never leaves the server, and a forwarded
consent link still fails at /finish because the other browser doesn't hold the cookie.
"""
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlencode

import jwt
from fastapi import Request
from fastapi.responses import RedirectResponse

from app.core.config import settings
from app.core.crypto import decrypt_str, encrypt_str

TICKET_TYPE = "oauth_hop"
TTL = 600

# Set while /finish runs on an agency's address: the integrations' callbacks send the browser back there.
_base: ContextVar[str | None] = ContextVar("oauth_hop_base", default=None)


def frontend_base() -> str:
    """Where a connect flow sends the browser back to: the agency's address during /finish, else Lead Orbit's."""
    return _base.get() or settings.FRONTEND_URL.rstrip("/")


@contextmanager
def returning_to(base: str) -> Iterator[None]:
    token = _base.set(base)
    try:
        yield
    finally:
        _base.reset(token)


def state_claims(host: str | None) -> dict:
    """Extra claims for a connect flow's signed state: the agency's address it started on, if any."""
    return {"rh": host} if host else {}


def _clean(host: str | None) -> str:
    return (host or "").split(":", 1)[0].strip().lower().rstrip(".")


def _live(host: str | None) -> bool:
    from app.core import host_org

    return bool(host) and host_org.lookup(host) is not None


def agency_host(request: Request) -> str | None:
    """The agency's address when the request came in on one (a live white-label domain), else None."""
    from app.core import host_org

    if not host_org.current.get():
        return None
    h = _clean(request.headers.get("host"))
    return h if _live(h) else None


def finish_path(callback_path: str) -> str:
    """The /finish path next to a callback path (same cookie path, so the browser cookie is sent there)."""
    return callback_path.rsplit("/", 1)[0] + "/finish"


def forward(request: Request, state: str | None, *, code: str | None, error: str | None,
            error_description: str | None = None) -> str | None:
    """On Lead Orbit's callback: the agency's /finish URL when the state names an agency's address, else None
    (finish here as usual). The state's signature and expiry are checked here; everything else at /finish."""
    try:
        st = jwt.decode(state or "", settings.SECRET_KEY, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    rh = _clean(st.get("rh"))
    if not rh or not _live(rh):
        return None  # not an agency flow, or the address was removed meanwhile: fails the normal way
    path = finish_path(request.url.path)
    ticket = jwt.encode({"typ": TICKET_TYPE, "path": path, "st": state,
                         "c": encrypt_str(code[:4000]) if code else None,
                         "e": (error or None) and error[:100], "ed": (error_description or None) and error_description[:500],
                         "exp": int(time.time()) + TTL}, settings.SECRET_KEY, algorithm="HS256")
    return f"https://{rh}{path}?" + urlencode({"t": ticket})


class HopError(Exception):
    pass


def read(request: Request, ticket: str) -> dict:
    """On the agency's /finish: the forwarded callback (state, code, error, error_description, base). Refused unless
    it was made for this path and this address."""
    try:
        t = jwt.decode(ticket, settings.SECRET_KEY, algorithms=["HS256"])
        st = jwt.decode(t.get("st") or "", settings.SECRET_KEY, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HopError("invalid") from exc
    here = agency_host(request)
    if t.get("typ") != TICKET_TYPE or t.get("path") != request.url.path or not here or _clean(st.get("rh")) != here:
        raise HopError("invalid")
    try:
        code = decrypt_str(t["c"]) if t.get("c") else None
    except ValueError as exc:
        raise HopError("invalid") from exc
    return {"state": t["st"], "code": code, "error": t.get("e"), "error_description": t.get("ed"),
            "base": f"https://{here}"}


def home(request: Request) -> str:
    """Where to send a browser whose /finish ticket is no good: this agency address's home, else Lead Orbit's."""
    h = agency_host(request)
    return f"https://{h}/" if h else f"{settings.FRONTEND_URL.rstrip('/')}/"


def _redirect(url: str) -> RedirectResponse:
    resp = RedirectResponse(url, status_code=302)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"  # the ticket stays out of the next page's Referer
    return resp


def forward_response(url: str) -> RedirectResponse:
    return _redirect(url)


def finish_response(request: Request, ticket: str, *, cookie: str, cookie_path: str,
                    run: Callable[[dict, str | None], str]) -> RedirectResponse:
    """The agency's /finish route: run the integration's callback with this browser's cookie, return there."""
    try:
        hop = read(request, ticket)
    except HopError:
        url = home(request)
    else:
        with returning_to(hop["base"]):
            url = run(hop, request.cookies.get(cookie))
    resp = _redirect(url)
    resp.delete_cookie(cookie, path=cookie_path, secure=settings.COOKIE_SECURE, httponly=True, samesite="lax")
    return resp
