"""Talking to Meta for Messenger and Instagram DMs: Facebook Login (the Pages a person manages and the Instagram
professional account linked to each), subscribing a Page to message events, sending a reply, reading a person's
name, and downloading a file someone sent (from Meta's CDN only).

Secrets never go in a URL: codes and the app secret are form data, tokens a bearer header. `SimulatedSocial` has the
same methods and never makes a network call (a test Page, before Meta approves the app, and in tests)."""
import ipaddress
import uuid
from urllib.parse import urlencode, urlsplit

import httpx

from app.core.config import settings
from app.providers.whatsapp.client import MetaError, _client, _error, graph_url

SUBSCRIBED_FIELDS = "messages,messaging_postbacks,message_deliveries,message_reads,message_echoes"
# Files people send are served from Meta's CDNs; nothing else is ever downloaded (no SSRF through a webhook body).
CDN_SUFFIXES = (".fbcdn.net", ".fbsbx.com", ".cdninstagram.com", ".facebook.com", ".instagram.com")
MAX_DOWNLOAD = 25 * 1024 * 1024


def login_url(redirect_uri: str, state: str) -> str:
    q = {"client_id": settings.META_APP_ID, "redirect_uri": redirect_uri, "state": state, "response_type": "code"}
    if settings.META_DMS_CONFIG_ID:
        q["config_id"] = settings.META_DMS_CONFIG_ID
    else:
        q["scope"] = settings.META_DMS_SCOPES
    return f"https://www.facebook.com/{settings.META_GRAPH_VERSION}/dialog/oauth?{urlencode(q)}"


def _get(path: str, token: str, params: dict | None = None) -> dict:
    with _client() as c:
        r = c.get(graph_url(path), params=params or {}, headers={"Authorization": f"Bearer {token}"})
    if r.status_code >= 400:
        raise _error(r)
    return r.json() or {}


def managed_pages(user_token: str) -> list[dict]:
    """[{id, name, access_token, ig_user_id, ig_username}] for the Pages the person can message from."""
    out: list[dict] = []
    data = _get("me/accounts", user_token, {
        "fields": "id,name,access_token,tasks,instagram_business_account{id,username}", "limit": 100})
    for p in data.get("data") or []:
        tasks = set(p.get("tasks") or [])
        if not p.get("access_token") or (tasks and not tasks & {"MANAGE", "MODERATE", "MESSAGING"}):
            continue
        ig = p.get("instagram_business_account") or {}
        out.append({"id": str(p["id"]), "name": str(p.get("name") or p["id"]), "access_token": p["access_token"],
                    "ig_user_id": str(ig["id"]) if ig.get("id") else None, "ig_username": ig.get("username")})
    return out


def cdn_url_ok(url: str | None) -> bool:
    try:
        u = urlsplit(url or "")
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not host or u.username or u.password or (u.port not in (None, 443)):
        return False
    try:
        ipaddress.ip_address(host)
        return False  # a bare IP is never Meta's CDN
    except ValueError:
        pass
    return any(host.endswith(s) for s in CDN_SUFFIXES)


def download(url: str) -> tuple[bytes, str]:
    """(bytes, MIME type) of a file from Meta's CDN. No token is sent and redirects are not followed."""
    if not cdn_url_ok(url):
        raise MetaError("Not a Meta file link", "bad_url")
    try:
        with _client() as c, c.stream("GET", url, follow_redirects=False) as r:
            if r.status_code != 200:
                raise MetaError(f"Meta returned {r.status_code} for the file", "download_failed",
                                transient=r.status_code >= 500)
            buf = bytearray()
            for chunk in r.iter_bytes():
                buf += chunk
                if len(buf) > MAX_DOWNLOAD:
                    raise MetaError("The file is too large", "too_large")
            mime = (r.headers.get("content-type") or "application/octet-stream").split(";")[0].strip()[:100]
            return bytes(buf), mime
    except httpx.HTTPError as exc:
        raise MetaError(f"Couldn't download the file: {type(exc).__name__}", "network", transient=True) from exc


class MetaSocial:
    simulated = False

    def __init__(self, page_id: str, page_token: str):
        self.page_id, self.token = page_id, page_token

    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {self.token}"}

    def subscribe(self) -> None:
        with _client() as c:
            r = c.post(graph_url(f"{self.page_id}/subscribed_apps"), data={"subscribed_fields": SUBSCRIBED_FIELDS},
                       headers=self._auth())
        if r.status_code >= 400:
            raise _error(r)

    def unsubscribe(self) -> None:
        with _client() as c:
            r = c.delete(graph_url(f"{self.page_id}/subscribed_apps"), headers=self._auth())
        if r.status_code >= 400:
            raise _error(r)

    def send_text(self, recipient_id: str, text: str, tag: str | None = None) -> str:
        """Meta's message id. `tag` HUMAN_AGENT answers after the 24-hour window (up to 7 days)."""
        body: dict = {"recipient": {"id": recipient_id}, "message": {"text": text},
                      "messaging_type": "MESSAGE_TAG" if tag else "RESPONSE"}
        if tag:
            body["tag"] = tag
        try:
            with _client() as c:
                r = c.post(graph_url(f"{self.page_id}/messages"), json=body, headers=self._auth())
        except httpx.HTTPError as exc:
            raise MetaError(f"Couldn't reach Meta: {type(exc).__name__}", "network", transient=True) from exc
        if r.status_code >= 400:
            raise _error(r)
        mid = (r.json() or {}).get("message_id")
        if not mid:
            raise MetaError("Meta didn't return a message id", "no_id")
        return str(mid)

    def profile(self, user_id: str, channel: str) -> dict:
        """{"name", "username"} of the person (best effort; Meta may refuse without the right permission)."""
        fields = "name,username" if channel == "instagram" else "first_name,last_name,name"
        try:
            d = _get(str(user_id), self.token, {"fields": fields})
        except (MetaError, httpx.HTTPError):
            return {}
        name = d.get("name") or " ".join(x for x in (d.get("first_name"), d.get("last_name")) if x)
        return {"name": (name or None), "username": d.get("username")}


class SimulatedSocial:
    """A test Page. Nothing reaches Meta; sent messages get made-up ids."""
    simulated = True

    def __init__(self, page_id: str = "sim-page", page_token: str = ""):
        self.page_id = page_id

    def subscribe(self) -> None:
        return None

    def unsubscribe(self) -> None:
        return None

    def send_text(self, recipient_id: str, text: str, tag: str | None = None) -> str:
        if str(recipient_id).endswith("1111"):
            raise MetaError("Test person can't receive messages (ends in 1111)", "551")
        return f"sim-mid-{uuid.uuid4().hex}"

    def profile(self, user_id: str, channel: str) -> dict:
        return {}


def for_account(account) -> "MetaSocial | SimulatedSocial":
    from app.core.crypto import decrypt_str

    if account.simulated or not settings.social_dms_live or not account.page_token_encrypted:
        return SimulatedSocial(account.page_id or "sim-page")
    return MetaSocial(account.page_id, decrypt_str(account.page_token_encrypted))
