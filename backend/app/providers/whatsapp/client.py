"""Talking to Meta for WhatsApp: the Cloud API (messages, templates, numbers) and the Embedded Signup token exchange.

`MetaWhatsApp` calls graph.facebook.com with the business's own access token. `SimulatedWhatsApp` has the same
methods, never makes a network call, writes every message to a local outbox (shown on the dev page), approves
templates at once (unless the name contains "reject"), and fails sends to numbers ending in 1111.
`for_account()` picks one: simulated accounts and non-live mode always simulate."""
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.utils.time import utcnow

log = get_logger(__name__)
transport: httpx.BaseTransport | None = None  # tests install httpx.MockTransport here

# Meta error codes worth retrying later (rate limits, temporary outages).
TRANSIENT_CODES = {"4", "17", "32", "80007", "130429", "131000", "131016", "133004"}


@dataclass
class SendResult:
    accepted: bool
    provider_message_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    transient: bool = False
    raw: dict = field(default_factory=dict)


class MetaError(Exception):
    def __init__(self, message: str, code: str | None = None, transient: bool = False):
        super().__init__(message)
        self.code, self.transient = code, transient


def graph_url(path: str) -> str:
    return f"https://graph.facebook.com/{settings.META_GRAPH_VERSION}/{path.lstrip('/')}"


def _error(r: httpx.Response) -> MetaError:
    try:
        err = (r.json() or {}).get("error") or {}
    except ValueError:
        err = {}
    code = str(err.get("code") or r.status_code)
    detail = ((err.get("error_data") or {}).get("details") or err.get("message") or r.text or "Meta error")[:400]
    return MetaError(detail, code, transient=r.status_code >= 500 or code in TRANSIENT_CODES)


def _client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(20.0, connect=8.0), transport=transport)


# ------------------------------------------------------------------ Embedded Signup (app-level calls)


def signup_url(redirect_uri: str, state: str) -> str:
    """Meta's sign-up dialog (Facebook Login for Business with the WhatsApp Embedded Signup configuration)."""
    from urllib.parse import urlencode

    extras = json.dumps({"setup": {}, "featureType": "", "sessionInfoVersion": "3"})
    q = urlencode({"client_id": settings.META_APP_ID, "config_id": settings.META_CONFIG_ID, "response_type": "code",
                   "override_default_response_type": "true", "redirect_uri": redirect_uri, "state": state,
                   "extras": extras})
    return f"https://www.facebook.com/{settings.META_GRAPH_VERSION}/dialog/oauth?{q}"


def exchange_code(code: str, redirect_uri: str) -> str:
    """The business integration access token for the business that just signed up."""
    with _client() as c:
        # A form POST, so the app secret and the code never appear in a URL (URLs end up in logs).
        r = c.post(graph_url("oauth/access_token"), data={
            "client_id": settings.META_APP_ID, "client_secret": settings.META_APP_SECRET, "code": code,
            "redirect_uri": redirect_uri})
    if r.status_code != 200:
        raise _error(r)
    token = (r.json() or {}).get("access_token")
    if not token:
        raise MetaError("Meta didn't return an access token", "no_token")
    return str(token)


def shared_waba_ids(token: str) -> list[str]:
    """The WhatsApp Business Accounts the business shared with Lead Orbit during sign-up."""
    with _client() as c:
        r = c.get(graph_url("debug_token"), params={"input_token": token},
                  headers={"Authorization": f"Bearer {settings.META_APP_ID}|{settings.META_APP_SECRET}"})
    if r.status_code != 200:
        raise _error(r)
    ids: list[str] = []
    for s in (r.json().get("data") or {}).get("granular_scopes") or []:
        if s.get("scope") in ("whatsapp_business_management", "whatsapp_business_messaging"):
            ids += [str(x) for x in s.get("target_ids") or [] if str(x) not in ids]
    return ids


# ------------------------------------------------------------------ per-business calls


class MetaWhatsApp:
    simulated = False

    def __init__(self, token: str, waba_id: str, phone_number_id: str):
        self.token, self.waba_id, self.phone_number_id = token, waba_id, phone_number_id

    def _call(self, method: str, path: str, **kw) -> dict:
        with _client() as c:
            r = c.request(method, graph_url(path), headers={"Authorization": f"Bearer {self.token}"}, **kw)
        if r.status_code >= 400:
            raise _error(r)
        return r.json() if r.content else {}

    def phone_numbers(self) -> list[dict]:
        return self._call("GET", f"{self.waba_id}/phone_numbers", params={
            "fields": "id,display_phone_number,verified_name,quality_rating,messaging_limit_tier"}).get("data") or []

    def subscribe_app(self) -> None:
        self._call("POST", f"{self.waba_id}/subscribed_apps")

    def register_number(self, pin: str) -> None:
        try:
            self._call("POST", f"{self.phone_number_id}/register", json={"messaging_product": "whatsapp", "pin": pin})
        except MetaError as exc:
            if "already registered" not in str(exc).lower():
                raise

    def send(self, to: str, payload: dict) -> SendResult:
        body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **payload}
        try:
            out = self._call("POST", f"{self.phone_number_id}/messages", json=body)
        except MetaError as exc:
            return SendResult(False, error_code=exc.code, error_message=str(exc), transient=exc.transient)
        except httpx.HTTPError as exc:
            return SendResult(False, error_code="network", error_message=str(exc)[:300], transient=True)
        mid = ((out.get("messages") or [{}])[0]).get("id")
        return SendResult(True, provider_message_id=mid, raw=out)

    def mark_read(self, message_id: str) -> None:
        try:
            self._call("POST", f"{self.phone_number_id}/messages",
                       json={"messaging_product": "whatsapp", "status": "read", "message_id": message_id})
        except (MetaError, httpx.HTTPError):
            pass  # best effort: the blue ticks are a courtesy

    def submit_template(self, definition: dict) -> dict:
        return self._call("POST", f"{self.waba_id}/message_templates", json=definition)

    def upload_media(self, data: bytes, mime: str, filename: str) -> str:
        """Upload a file for sending; returns Meta's media id (valid 30 days)."""
        try:
            out = self._call("POST", f"{self.phone_number_id}/media", data={"messaging_product": "whatsapp", "type": mime},
                             files={"file": (filename, data, mime)})
        except httpx.HTTPError as exc:
            raise MetaError(f"Couldn't reach WhatsApp: {type(exc).__name__}", "network", transient=True) from exc
        if not out.get("id"):
            raise MetaError("WhatsApp didn't return a media id", "no_media_id")
        return str(out["id"])

    def upload_header_example(self, data: bytes, mime: str, filename: str) -> str:
        """A template's photo, video or PDF header for Meta's review (Resumable Upload API); returns the handle that
        goes in the template's example."""
        try:
            with _client() as c:
                r = c.post(graph_url(f"{settings.META_APP_ID}/uploads"),
                           params={"file_name": filename, "file_length": len(data), "file_type": mime},
                           headers={"Authorization": f"Bearer {self.token}"})
                if r.status_code >= 400:
                    raise _error(r)
                session = str((r.json() or {}).get("id") or "")
                if not session.startswith("upload:"):
                    raise MetaError("Meta didn't start the upload", "no_upload_session")
                r = c.post(graph_url(session), content=data,
                           headers={"Authorization": f"OAuth {self.token}", "file_offset": "0"})
                if r.status_code >= 400:
                    raise _error(r)
        except httpx.HTTPError as exc:
            raise MetaError(f"Couldn't reach Meta: {type(exc).__name__}", "network", transient=True) from exc
        handle = (r.json() or {}).get("h")
        if not handle:
            raise MetaError("Meta didn't return a file handle", "no_handle")
        return str(handle)

    def download_media(self, media_id: str) -> tuple[bytes, str]:
        """A file someone sent: Meta gives a short-lived URL that needs the same token."""
        info = self._call("GET", media_id)
        url = info.get("url")
        if not url or not str(url).startswith("https://"):
            raise MetaError("WhatsApp didn't return the file", "no_media_url")
        with _client() as c:
            r = c.get(url, headers={"Authorization": f"Bearer {self.token}"})
        if r.status_code >= 400:
            raise _error(r)
        if len(r.content) > 100 * 1024 * 1024:
            raise MetaError("The file is too large", "too_large")
        return r.content, str(info.get("mime_type") or r.headers.get("content-type") or "application/octet-stream")

    def list_templates(self) -> list[dict]:
        return self._call("GET", f"{self.waba_id}/message_templates", params={
            "fields": "id,name,language,status,category,rejected_reason", "limit": 250}).get("data") or []

    def delete_template(self, name: str) -> None:
        self._call("DELETE", f"{self.waba_id}/message_templates", params={"name": name})


def outbox_path() -> Path:
    return Path(settings.SIMULATION_MAILBOX_PATH).parent / "whatsapp_outbox"


class SimulatedWhatsApp:
    """Never reaches Meta. Sends to numbers ending 1111 fail (as if the number isn't on WhatsApp)."""
    simulated = True

    def __init__(self, waba_id: str = "sim-waba", phone_number_id: str = "sim-phone"):
        self.waba_id, self.phone_number_id = waba_id, phone_number_id

    def phone_numbers(self) -> list[dict]:
        return [{"id": self.phone_number_id, "display_phone_number": "+91 90000 00000", "verified_name": "Simulated",
                 "quality_rating": "GREEN", "messaging_limit_tier": "TIER_1K"}]

    def subscribe_app(self) -> None:
        return None

    def register_number(self, pin: str) -> None:
        return None

    def send(self, to: str, payload: dict) -> SendResult:
        if to.endswith("1111"):
            return SendResult(False, error_code="131026", error_message="Message undeliverable (simulated: number "
                              "isn't on WhatsApp)")
        box = outbox_path()
        box.mkdir(parents=True, exist_ok=True)
        mid = f"wamid.sim-{uuid.uuid4().hex}"
        record = {"id": mid, "to": to, "payload": payload, "created_at": utcnow().isoformat()}
        (box / f"{utcnow().strftime('%Y%m%dT%H%M%S%f')}_{mid}.json").write_text(json.dumps(record), encoding="utf-8")
        return SendResult(True, provider_message_id=mid)

    def mark_read(self, message_id: str) -> None:
        return None

    def upload_media(self, data: bytes, mime: str, filename: str) -> str:
        return f"sim-media-{uuid.uuid4().hex[:12]}"

    def upload_header_example(self, data: bytes, mime: str, filename: str) -> str:
        return f"sim-handle-{uuid.uuid4().hex[:12]}"

    def download_media(self, media_id: str) -> tuple[bytes, str]:
        raise MetaError("Files people send can't be downloaded on a test number", "simulated")

    def submit_template(self, definition: dict) -> dict:
        status = "REJECTED" if "reject" in definition.get("name", "") else "APPROVED"
        return {"id": f"sim-{uuid.uuid4().hex[:12]}", "status": status, "category": definition.get("category")}

    def list_templates(self) -> list[dict]:
        return []

    def delete_template(self, name: str) -> None:
        return None


def for_account(account) -> "MetaWhatsApp | SimulatedWhatsApp":
    from app.core.crypto import decrypt_str

    if account.simulated or not settings.whatsapp_live or not account.access_token_encrypted:
        return SimulatedWhatsApp(account.waba_id, account.phone_number_id)
    return MetaWhatsApp(decrypt_str(account.access_token_encrypted), account.waba_id, account.phone_number_id)


OUTBOX_KEEP_DAYS = 7
OUTBOX_KEEP_FILES = 2000


def prune_outbox(keep_days: int = OUTBOX_KEEP_DAYS, keep_files: int = OUTBOX_KEEP_FILES) -> int:
    """Test numbers' outbox: drop files older than a week, and the oldest beyond the newest 2,000."""
    import time

    box = outbox_path()
    if not box.exists():
        return 0
    files = sorted(box.glob("*.json"), reverse=True)  # names start with a timestamp: newest first
    cutoff = time.time() - keep_days * 86400
    n = 0
    for i, f in enumerate(files):
        try:
            if i >= keep_files or f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)
                n += 1
        except OSError:
            continue
    return n


def erase_from_outbox(wa_id: str) -> int:
    """Erasure: remove test-outbox files sent to this number."""
    box = outbox_path()
    if not box.exists() or not wa_id:
        return 0
    n = 0
    for f in box.glob("*.json"):
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("to") == wa_id:
                f.unlink(missing_ok=True)
                n += 1
        except (OSError, ValueError):
            continue
    return n


def read_outbox(limit: int = 100) -> list[dict]:
    box = outbox_path()
    if not box.exists():
        return []
    files = sorted(box.glob("*.json"), reverse=True)[:limit]
    return [json.loads(p.read_text(encoding="utf-8")) for p in files]
