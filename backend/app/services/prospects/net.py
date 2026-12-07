"""Polite access to the open-data services and websites prospecting uses.

* One identifying User-Agent everywhere: "LeadOrbitBot/1.0 (+<info URL>; <contact email>)" (both from settings,
  never hard-coded), as Nominatim, Overpass, Wikidata and GeoNames ask.
* `Throttle`: a minimum interval between requests to one service (Nominatim: 1 request a second), shared by the
  threads of a worker process.
* `request_json`: GET/POST with a timeout, and exponential backoff on 429/502/503/504 (honouring Retry-After,
  capped), trying each configured mirror in turn. Never retried: other 4xx errors.
"""
import threading
import time
from collections.abc import Sequence

import httpx

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)

BOT_TOKEN = "LeadOrbitBot"  # the name robots.txt rules are matched against


def user_agent() -> str:
    info = settings.PROSPECT_BOT_INFO_URL or settings.FRONTEND_URL
    extra = f"; {settings.PROSPECT_BOT_CONTACT_EMAIL}" if settings.PROSPECT_BOT_CONTACT_EMAIL else ""
    return f"{BOT_TOKEN}/1.0 (+{info}{extra})"


class Throttle:
    """At most one request per `interval` seconds (per process)."""

    def __init__(self, interval: float):
        self.interval = interval
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        with self._lock:
            pause = self.interval - (time.monotonic() - self._last)
            if pause > 0:
                sleep(pause)
            self._last = time.monotonic()


def sleep(seconds: float) -> None:
    """Indirection so tests can skip real waiting."""
    time.sleep(seconds)


class ServiceBusy(Exception):
    """Every mirror answered 429/5xx (or timed out) after the retries."""


RETRY_STATUS = (429, 502, 503, 504)


def request_json(method: str, urls: Sequence[str], *, params: dict | None = None, data: dict | None = None,
                 timeout: float = 30.0, attempts: int = 3, throttle: Throttle | None = None,
                 headers: dict | None = None, accept=None):
    """JSON from the first mirror that answers. Raises ServiceBusy or httpx.HTTPStatusError (non-retryable).

    A 200 whose body isn't JSON (a busy or error page) counts as no answer, and so does JSON that `accept(data)`
    rejects (e.g. Overpass's "runtime error" remark): the next mirror is tried."""
    hdrs = {"User-Agent": user_agent(), "Accept": "application/json", **(headers or {})}
    delay = 2.0
    last: str = ""
    for attempt in range(attempts):
        for url in urls:
            if throttle:
                throttle.wait()
            try:
                r = httpx.request(method, url, params=params, data=data, headers=hdrs, timeout=timeout)
            except httpx.TimeoutException:
                last = f"{url}: timeout"
                continue
            except httpx.TransportError as exc:
                last = f"{url}: {type(exc).__name__}"
                continue
            if r.status_code in RETRY_STATUS:
                last = f"{url}: HTTP {r.status_code}"
                retry_after = r.headers.get("retry-after", "")
                if retry_after.isdigit():
                    delay = max(delay, min(float(retry_after), 60.0))
                continue
            r.raise_for_status()
            try:
                data = r.json()
            except ValueError:
                last = f"{url}: answer was not JSON"
                continue
            if accept is not None and not accept(data):
                last = f"{url}: " + (str(data.get("remark"))[:150] if isinstance(data, dict) and data.get("remark")
                                     else "unusable answer")
                continue
            return data
        if attempt < attempts - 1:
            log.info("prospect_service_backoff", last=last, wait=delay)
            sleep(delay)
            delay = min(delay * 2, 60.0)
    raise ServiceBusy(last or "no answer")
