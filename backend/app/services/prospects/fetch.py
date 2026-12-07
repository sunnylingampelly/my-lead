"""Safe fetching of other people's websites (and public job-board APIs).

Only http(s) to public IP addresses: every hop (including each redirect) is resolved and rejected if any address
is private, loopback, link-local, multicast or reserved, so a hostile "company website" can't make the server
read internal services (SSRF). Small time and size limits; bot challenges (CAPTCHA) are reported, never retried
around. Every request identifies itself (see net.user_agent); robots.txt rules are applied by the crawler, which can
check each redirect hop through `allow`.
"""
import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.config import settings

MAX_BYTES = 1_500_000
MAX_REDIRECTS = 4


class FetchError(Exception):
    """kind: blocked|robots|unreachable|challenged|too_large|http|not_html"""

    def __init__(self, kind: str, message: str = "", status: int | None = None):
        super().__init__(message or kind)
        self.kind = kind
        self.status = status


@dataclass
class Page:
    url: str  # final URL after redirects
    status: int
    text: str
    content_type: str


def _public(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False
    addrs = {i[4][0] for i in infos}
    if not addrs:
        return False
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved
                or ip.is_unspecified or (ip.version == 6 and ip.ipv4_mapped and not ip.ipv4_mapped.is_global)):
            return False
    return True


def check_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError("blocked", "Only public http(s) addresses can be fetched")
    if parts.port not in (None, 80, 443):
        raise FetchError("blocked", "Only standard web ports can be fetched")
    if not _public(parts.hostname):
        raise FetchError("blocked", "The address isn't on the public internet")
    return url


_CHALLENGE_MARKERS = ("cf-browser-verification", "challenge-platform", "Attention Required! | Cloudflare",
                      "sgcaptcha", "Just a moment...", "g-recaptcha", "h-captcha", "captcha-delivery")


def fetch(url: str, *, accept: str = "text/html", max_bytes: int | None = None, json: bool = False,
          types: tuple[str, ...] = ("html", "xml"), allow: Callable[[str], bool] | None = None) -> Page:
    """GET a public URL safely. Raises FetchError. `types`: accepted content types (substrings); `allow`: checked
    for the URL and every redirect target (robots.txt), FetchError("robots") when it says no."""
    from app.services.prospects.net import user_agent

    max_bytes = max_bytes or settings.PROSPECT_CRAWL_MAX_BYTES or MAX_BYTES
    timeout = httpx.Timeout(settings.PROSPECT_FETCH_TIMEOUT_SECONDS, connect=5.0)
    headers = {"User-Agent": user_agent(), "Accept": "application/json" if json else accept,
               "Accept-Language": "en"}
    current = url
    with httpx.Client(timeout=timeout, headers=headers, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            check_url(current)
            if allow is not None and not allow(current):
                raise FetchError("robots", "robots.txt asks us not to read this page")
            try:
                with client.stream("GET", current) as r:
                    if r.is_redirect and r.headers.get("location"):
                        current = urljoin(current, r.headers["location"])
                        continue
                    ctype = r.headers.get("content-type", "")
                    if not json and ctype and not any(t in ctype for t in types):
                        raise FetchError("not_html", ctype[:80])
                    body = b""
                    for chunk in r.iter_bytes():
                        body += chunk
                        if len(body) > max_bytes:
                            raise FetchError("too_large")
                    text = body.decode(r.encoding or "utf-8", errors="replace")
                    if r.status_code in (403, 429, 503) and any(m in text for m in _CHALLENGE_MARKERS):
                        raise FetchError("challenged", f"HTTP {r.status_code}", r.status_code)
                    if r.status_code >= 400:
                        raise FetchError("http", f"HTTP {r.status_code}", r.status_code)
                    return Page(str(r.url), r.status_code, text, ctype)
            except httpx.HTTPError as exc:
                raise FetchError("unreachable", type(exc).__name__) from exc
    raise FetchError("unreachable", "Too many redirects")
