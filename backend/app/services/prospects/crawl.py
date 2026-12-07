"""The polite website crawler for prospect research.

Rules it never breaks:
* robots.txt (urllib.robotparser) is read first and obeyed for every page and every redirect hop, for the
  "LeadOrbitBot" user agent. Per RFC 9309: robots.txt missing (4xx) = everything allowed; server error (5xx) =
  nothing allowed. Crawl-delay / Request-rate are honoured (a long delay means fewer pages, never a shorter wait).
* One page at a time per website (a per-domain lock, shared across worker processes through Redis when available),
  at least PROSPECT_CRAWL_MIN_DELAY_SECONDS between pages, a global request rate per worker process, a time budget
  per site, at most PROSPECT_CRAWL_MAX_PAGES pages and PROSPECT_CRAWL_MAX_BYTES per page, same site only.
* Public pages only: no logging in (sign-in pages are skipped), no CAPTCHA or bot-challenge workarounds (the crawl
  stops), no paywalls. Only the pages that hold business contact facts: home, contact, team/leadership, about,
  careers (from links on the site, or its sitemap).
* Optional JavaScript rendering (Playwright) only when PROSPECT_RENDER_JS is on and the HTML is clearly an empty
  JavaScript shell; imported lazily, never required.
"""
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from app.core.config import settings
from app.core.logging import get_logger
from app.services.prospects import extract as ex
from app.services.prospects import net
from app.services.prospects.fetch import FetchError, Page, fetch

log = get_logger(__name__)


# ------------------------------------------------------------------ robots.txt

@dataclass
class Robots:
    parser: RobotFileParser | None  # None = everything allowed
    disallow_all: bool = False
    sitemaps: list[str] = field(default_factory=list)

    def allowed(self, url: str) -> bool:
        if self.disallow_all:
            return False
        return True if self.parser is None else self.parser.can_fetch(net.BOT_TOKEN, url)

    @property
    def delay(self) -> float:
        if self.parser is None:
            return 0.0
        d = self.parser.crawl_delay(net.BOT_TOKEN)
        if d:
            return float(d)
        rate = self.parser.request_rate(net.BOT_TOKEN)
        return rate.seconds / max(rate.requests, 1) if rate else 0.0


def parse_robots(text: str) -> Robots:
    rp = RobotFileParser()
    rp.parse(text.splitlines())
    return Robots(rp, sitemaps=list(rp.site_maps() or []))


_robots_cache: dict[str, tuple[float, Robots]] = {}
_robots_lock = threading.Lock()


def robots_for(origin: str, getter: Callable[..., Page] | None = None) -> Robots:
    """robots.txt of scheme://host, cached for a day."""
    with _robots_lock:
        hit = _robots_cache.get(origin)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    get = getter or fetch
    try:
        page = get(origin + "/robots.txt", accept="text/plain", types=("text", "plain", "octet-stream"),
                   max_bytes=500_000)
        rob = parse_robots(page.text)
    except FetchError as exc:
        if exc.kind == "http" and exc.status and 400 <= exc.status < 500:
            rob = Robots(None)  # no robots.txt: allowed
        elif exc.kind in ("not_html", "too_large"):
            rob = Robots(None)
        else:
            rob = Robots(None, disallow_all=True)  # 5xx / unreachable / challenged: treat as "keep out"
    with _robots_lock:
        _robots_cache[origin] = (time.monotonic() + 86_400, rob)
    return rob


def clear_caches() -> None:
    with _robots_lock:
        _robots_cache.clear()


# ------------------------------------------------------------------ rate limits and the per-domain lock

class _Bucket:
    def __init__(self):
        self.lock = threading.Lock()
        self.next = 0.0

    def take(self) -> None:
        rps = max(settings.PROSPECT_CRAWL_GLOBAL_RPS, 0.1)
        with self.lock:
            now = time.monotonic()
            wait = self.next - now
            self.next = max(now, self.next) + 1.0 / rps
        if wait > 0:
            net.sleep(wait)


_global = _Bucket()
_local_locks: dict[str, threading.Lock] = {}
_local_guard = threading.Lock()
_redis_down_until = [0.0]


def _redis():
    if settings.CELERY_TASK_ALWAYS_EAGER or time.monotonic() < _redis_down_until[0]:
        return None
    try:
        import redis

        r = redis.Redis.from_url(settings.REDIS_URL, socket_timeout=1, socket_connect_timeout=1)
        r.ping()
        return r
    except Exception:  # noqa: BLE001 - no Redis: the in-process lock still applies
        _redis_down_until[0] = time.monotonic() + 60
        return None


class DomainBusy(Exception):
    """Another worker is crawling this website right now."""


class domain_lock:  # noqa: N801 - used as a context manager
    def __init__(self, domain: str):
        self.domain = domain
        self.key = f"prospects:crawl:{domain}"
        self.r = None

    def __enter__(self):
        with _local_guard:
            lk = _local_locks.setdefault(self.domain, threading.Lock())
        if not lk.acquire(blocking=False):
            raise DomainBusy(self.domain)
        self.lk = lk
        self.r = _redis()
        if self.r is not None:
            ttl = int(settings.PROSPECT_CRAWL_SITE_BUDGET_SECONDS + 60)
            try:
                if not self.r.set(self.key, "1", nx=True, ex=ttl):
                    lk.release()
                    raise DomainBusy(self.domain)
            except DomainBusy:
                raise
            except Exception:  # noqa: BLE001
                self.r = None
        return self

    def __exit__(self, *exc):
        if self.r is not None:
            try:
                self.r.delete(self.key)
            except Exception:  # noqa: BLE001, S110
                pass
        self.lk.release()
        return False


# ------------------------------------------------------------------ crawling one site

@dataclass
class PageLog:
    url: str
    kind: str  # home|contact|team|about|careers|sitemap|jobs_api
    result: str  # fetched|robots|login|challenged|error:<kind>|budget|rendered


@dataclass
class SiteCrawl:
    domain: str
    status: str = "done"  # done|blocked|challenged|unreachable
    error: str | None = None
    docs: list[tuple[str, ex.Doc]] = field(default_factory=list)  # (kind, page)
    log: list[PageLog] = field(default_factory=list)
    robots: Robots | None = None

    @property
    def pages(self) -> int:
        return sum(1 for p in self.log if p.result in ("fetched", "rendered"))

    def log_dicts(self) -> list[dict]:
        return [{"url": p.url[:300], "kind": p.kind, "result": p.result} for p in self.log][:30]


Getter = Callable[..., Page]


def origin(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def _sitemap_urls(get: Getter, robots: Robots, origin: str, allow) -> list[str]:
    for sm in (robots.sitemaps or [origin + "/sitemap.xml"])[:2]:
        if not allow(sm):
            continue
        try:
            page = get(sm, accept="application/xml", types=("xml", "text"), max_bytes=800_000, allow=allow)
        except FetchError:
            continue
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", page.text)
        if locs:
            return locs[:2000]
    return []


def render_js(url: str) -> str | None:
    """HTML after JavaScript ran (Playwright, Chromium). None when Playwright isn't installed or fails."""
    try:
        from playwright.sync_api import sync_playwright  # optional dependency
    except ImportError:
        log.info("prospect_render_js_unavailable")
        return None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                page = browser.new_page(user_agent=net.user_agent())
                page.goto(url, timeout=int(settings.PROSPECT_FETCH_TIMEOUT_SECONDS * 2000), wait_until="networkidle")
                return page.content()[: settings.PROSPECT_CRAWL_MAX_BYTES]
            finally:
                browser.close()
    except Exception as exc:  # noqa: BLE001 - rendering is best-effort
        log.info("prospect_render_js_failed", error=type(exc).__name__)
        return None


def crawl_site(website: str, *, get: Getter | None = None, max_pages: int | None = None,
               polite: bool = True) -> SiteCrawl:
    """Read up to max_pages public pages of one website. `get` replaces the network fetcher (sample sites)."""
    get = get or fetch
    max_pages = max(1, max_pages or settings.PROSPECT_CRAWL_MAX_PAGES)
    start = website if "://" in website else f"https://{website}"
    domain = ex.domain_of(start) or ""
    out = SiteCrawl(domain=domain)
    deadline = time.monotonic() + settings.PROSPECT_CRAWL_SITE_BUDGET_SECONDS
    robots = robots_for(origin(start), get) if polite else Robots(None)
    out.robots = robots
    delay = max(settings.PROSPECT_CRAWL_MIN_DELAY_SECONDS, robots.delay) if polite else 0.0
    last = [0.0]

    def allow(url: str) -> bool:
        if not polite:
            return True
        here = origin(url)
        rob = robots if here == origin(start) else robots_for(here, get)
        return rob.allowed(url)

    def get_page(url: str, kind: str) -> ex.Doc | None:
        if polite:
            wait = last[0] + delay - time.monotonic()
            if time.monotonic() + max(wait, 0) > deadline:
                out.log.append(PageLog(url, kind, "budget"))
                return None
            if wait > 0:
                net.sleep(wait)
            _global.take()
        last[0] = time.monotonic()
        try:
            page = get(url, allow=allow)
        except FetchError as exc:
            out.log.append(PageLog(url, kind, "robots" if exc.kind == "robots" else
                                   "challenged" if exc.kind == "challenged" else f"error:{exc.kind}"))
            if exc.kind == "challenged":
                raise
            return None
        doc = ex.parse(page.url, page.text)
        if ex.is_login_wall(doc):
            out.log.append(PageLog(url, kind, "login"))
            return None
        if settings.PROSPECT_RENDER_JS and ex.is_js_shell(doc) and (html := render_js(page.url)):
            doc = ex.parse(page.url, html)
            out.log.append(PageLog(url, kind, "rendered"))
        else:
            out.log.append(PageLog(url, kind, "fetched"))
        return doc

    if not allow(start):
        out.status, out.error = "blocked", "robots.txt asks crawlers not to read this website"
        out.log.append(PageLog(start, "home", "robots"))
        return out
    try:
        home = get_page(start, "home")
    except FetchError as exc:
        out.status, out.error = "challenged", f"The website shows a bot check ({exc})"
        return out
    if home is None:
        last_result = out.log[-1].result if out.log else "error"
        out.status = "blocked" if last_result in ("robots", "login") else "unreachable"
        out.error = {"robots": "robots.txt asks crawlers not to read this website",
                     "login": "The website needs a sign-in"}.get(last_result, "The website could not be loaded")
        return out
    out.docs.append(("home", home))
    site = ex.domain_of(home.url) or domain  # after redirects (acme.com -> acme.in)
    out.domain = site
    queue = ex.page_links(home, site)
    if len(queue) < 3 and max_pages > 1:
        extra = _sitemap_urls(get, robots, origin(home.url), allow)
        if extra:
            out.log.append(PageLog(origin(home.url) + "/sitemap", "sitemap", "fetched"))
            seen = {u for _, u in queue}
            queue += [(k, u) for k, u in ex.page_links(ex.Doc(url=home.url), site, extra) if u not in seen]
    done = {home.url.rstrip("/"), start.rstrip("/")}
    i = 0
    requests = 1  # page requests so far (the home page), successful or not
    while i < len(queue) and requests < max_pages:
        kind, url = queue[i]
        i += 1
        if url.rstrip("/") in done:
            continue
        done.add(url.rstrip("/"))
        if allow(url):
            requests += 1
        try:
            doc = get_page(url, kind)
        except FetchError:
            out.error = "Stopped: the website showed a bot check"
            break
        if doc is None:
            if out.log and out.log[-1].result == "budget":
                break
            continue
        out.docs.append((kind, doc))
        kinds = {k for k, _ in queue}
        queue += [(k, u) for k, u in ex.page_links(doc, site) if k not in kinds and u.rstrip("/") not in done]
    return out
