"""Vobiz: Indian numbers bought inside Lead Orbit (services/voice/shop.py).

Lead Orbit holds one Vobiz master account (VOBIZ_AUTH_ID / VOBIZ_AUTH_TOKEN). Each workspace that buys numbers gets
a `customer_use` sub-account: the business completes KYC on Vobiz's hosted page (PAN + Aadhaar via DigiLocker for
people, PAN + GSTIN for companies), then numbers are bought on the master account and assigned to the sub-account.
Vobiz bills the master account; Lead Orbit charges the workspace's wallet.

Calls on the sub-account work like Plivo's (same call API, answer/hangup callbacks with CallUUID, From, To,
CallStatus, and a bidirectional <Stream> of base64 μ-law, 8 kHz), so VobizVoiceProvider reuses the Plivo adapter
with Vobiz's address and X-Auth-ID / X-Auth-Token headers. Vobiz signs neither callbacks nor streams: every URL
carries the connection's secret token, and inbound calls are confirmed with the API before an AI agent answers.

Docs: https://www.vobiz.ai/docs/ (call/make-call, applications/attach-number, sub-accounts, kyc, audio-streams).
"""
import secrets
from datetime import datetime
from urllib.parse import quote, urlparse

import httpx

from app.providers.voice import plivo
from app.providers.voice.base import TransientVoiceError
from app.providers.voice.plivo import PlivoVoiceProvider
from app.providers.voice.twilio import ProviderAuthError

API = "https://api.vobiz.ai/api/v1"
LIVE_STATUSES = ("in-progress", "ringing", "early-media", "answered", "queued")
BUSINESS_TYPES = ("individual", "proprietorship", "private_limited", "llp", "partnership", "public_limited",
                  "trust", "society", "huf", "government")


def _num(e164: str) -> str:
    """A number in a URL path: '+' encoded as %2B."""
    return quote(plivo.e164(e164), safe="")


def _request(auth: tuple[str, str], method: str, url: str, timeout: float, **kw) -> dict:
    try:
        r = httpx.request(method, url, headers={"X-Auth-ID": auth[0], "X-Auth-Token": auth[1]}, timeout=timeout,
                          **kw)
    except httpx.HTTPError as exc:
        raise TransientVoiceError(f"vobiz network error: {type(exc).__name__}") from exc
    if r.status_code == 429 or r.status_code >= 500:
        raise TransientVoiceError(f"vobiz status {r.status_code}")
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code in (401, 403):
        raise ProviderAuthError("Vobiz didn't accept the account credentials")
    if r.status_code >= 400:
        msg = (body or {}).get("error") or (body or {}).get("message") or (body or {}).get("detail")
        raise ValueError(str(msg or f"Vobiz returned {r.status_code}")[:300])
    return body if isinstance(body, dict) else {"items": body}


class VobizVoiceProvider(PlivoVoiceProvider):
    """Calls and inbound set-up on one workspace's Vobiz sub-account."""

    name = "vobiz"

    def __init__(self, auth_id: str, auth_token: str, timeout: float = 15.0):
        if not (auth_id and auth_token):
            raise ValueError("Vobiz auth ID and auth token are required")
        self._auth = (auth_id, auth_token)
        self._base = f"{API}/Account/{auth_id}/"
        self._timeout = timeout

    def _req(self, method: str, path: str, **kw) -> dict:
        return _request(self._auth, method, f"{self._base}{path}", self._timeout, **kw)

    def verify(self) -> str:
        self._req("GET", "numbers")
        return "Vobiz account"

    def call_live(self, call_uuid: str) -> bool:
        """True only for a call in progress on this account (a finished call's id can't be replayed)."""
        try:
            body = self._req("GET", f"Call/{call_uuid}")
        except ValueError:
            return False
        return str(body.get("call_status") or "").lower() in LIVE_STATUSES

    def list_numbers(self) -> list[dict]:
        body = self._req("GET", "numbers")
        return [{"number": plivo.e164(n["e164"]), "ref": plivo.e164(n["e164"]), "label": None}
                for n in body.get("items") or [] if isinstance(n, dict) and n.get("e164")]

    def ensure_application(self, app_id: str | None, name: str, answer_url: str, hangup_url: str) -> str:
        data = {"answer_url": answer_url, "answer_method": "POST", "hangup_url": hangup_url, "hangup_method": "POST"}
        if app_id:
            try:
                self._req("POST", f"Application/{app_id}/", json=data)
                return app_id
            except ValueError:
                pass
        body = self._req("POST", "Application/", json={"app_name": name[:60], **data})
        return str(body.get("app_id") or "")

    def configure_inbound(self, number_ref: str, app_id: str) -> None:
        self._req("POST", f"numbers/{_num(number_ref)}/application", json={"application_id": app_id})


class VobizPartner:
    """Lead Orbit's master account: sub-accounts, KYC, and buying and releasing numbers."""

    def __init__(self, auth_id: str, auth_token: str, timeout: float = 20.0):
        if not (auth_id and auth_token):
            raise ValueError("VOBIZ_AUTH_ID and VOBIZ_AUTH_TOKEN are required")
        self._auth = (auth_id, auth_token)
        self._id = auth_id
        self._timeout = timeout

    def _req(self, method: str, path: str, **kw) -> dict:
        return _request(self._auth, method, f"{API}/{path}", self._timeout, **kw)

    def create_sub_account(self, name: str, email: str, business_type: str) -> tuple[str, str]:
        """A sub-account that must pass its own KYC before it can call. Returns (auth_id, auth_token). `email` is a
        Lead Orbit address, never the customer's, so the customer can't take over the account's login."""
        body = self._req("POST", f"accounts/{self._id}/sub-accounts/", json={
            "name": name[:80], "email": email, "password": secrets.token_urlsafe(18) + "aA1!",
            "kyc_mode": "customer_use", "business_type": business_type, "enabled": True})
        sub = body.get("auth_credentials") or body.get("sub_account") or body
        auth_id, token = str(sub.get("auth_id") or ""), str(sub.get("auth_token") or "")
        if not (auth_id and token):
            raise ValueError("Vobiz didn't return the new account's credentials")
        return auth_id, token

    def kyc_session(self, sub_id: str, redirect_url: str) -> str:
        """A link to Vobiz's hosted KYC page; the browser comes back to redirect_url when done."""
        body = self._req("POST", f"sub-accounts/{sub_id}/kyc-sessions",
                         json={"account_auth_id": sub_id, "flow_type": "redirect", "redirect_url": redirect_url,
                               "expires_in_days": 7})
        url = str(body.get("widget_url") or "")
        host = (urlparse(url).hostname or "").lower()
        if not url.startswith("https://") or not (host == "vobiz.ai" or host.endswith(".vobiz.ai")):
            raise ValueError("Vobiz didn't return a KYC link")
        return url

    def kyc_status(self, sub_id: str) -> dict:
        """{'overall_status': verified|pending|failed|..., 'kyc_calls_blocked': bool, 'verifications': {...}}"""
        return self._req("GET", f"sub-accounts/{sub_id}/kyc/status")

    def inventory(self, country: str = "IN", search: str | None = None, per_page: int = 50) -> list[dict]:
        params = {"country": country, "page": 1, "per_page": min(per_page, 100)}
        if search:
            params["search"] = search
        body = self._req("GET", f"Account/{self._id}/inventory/numbers", params=params)
        return [n for n in body.get("items") or [] if isinstance(n, dict) and n.get("e164")]

    def purchase(self, e164: str, currency: str = "INR") -> dict:
        body = self._req("POST", f"Account/{self._id}/numbers/purchase-from-inventory",
                         json={"e164": plivo.e164(e164), "currency": currency})
        return body.get("number") or {}

    def assign(self, e164: str, sub_id: str) -> None:
        self._req("POST", f"account/{self._id}/numbers/{_num(e164)}/assign-subaccount",
                  json={"sub_account_id": sub_id})

    def release(self, e164: str) -> None:
        self._req("DELETE", f"Account/{self._id}/numbers/{_num(e164)}")

    def delete_sub_account(self, sub_id: str) -> None:
        """Close a workspace's sub-account (and with it the KYC record Vobiz keeps for it)."""
        self._req("DELETE", f"accounts/{self._id}/sub-accounts/{sub_id}")


def _ts(v) -> datetime | None:
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")) if v else None
    except ValueError:
        return None


def parse_callback(p: dict) -> dict:
    """Plivo's fields; Vobiz may leave out Duration, so talk time falls back to EndTime - AnswerTime."""
    out = plivo.parse_callback(p)
    if not out["talk_seconds"]:
        start, end = _ts(p.get("AnswerTime")), _ts(p.get("EndTime"))
        try:
            if start and end and end > start:
                out["talk_seconds"] = int((end - start).total_seconds())
        except TypeError:  # one time with a zone and one without
            pass
    return out
