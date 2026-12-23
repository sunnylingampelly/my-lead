"""Plivo voice adapter (the business's own Plivo account and numbers, India and worldwide).

An outbound call is POST /v1/Account/{auth_id}/Call/ with an answer URL: when the person answers, Plivo fetches it
and we reply with <Stream bidirectional="true" keepCallAlive="true">, so Plivo opens our WebSocket
(services/voice/exotel_stream.py with the Plivo wire) and streams the call audio both ways as base64 μ-law, 8 kHz.
Closing the stream ends the call. The hangup URL gets the final status and the talk time (Duration). Answer and
hangup URLs carry the connection's token and the call. Inbound: the connection's Plivo application (created by
Lead Orbit) points numbers at /public/voice/plivo/{token}/incoming.

Docs: https://www.plivo.com/docs/voice/api/call, https://www.plivo.com/docs/voice/xml/the-stream-element and
https://www.plivo.com/docs/voice/api/application
"""
from xml.sax.saxutils import escape

import httpx

from app.providers.voice.base import CallResult, OutboundCall, TransientVoiceError, VoiceProvider
from app.providers.voice.twilio import ProviderAuthError

API = "https://api.plivo.com/v1/Account"


def stream_xml(stream_url: str, status_url: str | None = None) -> str:
    extra = f' statusCallbackUrl="{escape(status_url)}" statusCallbackMethod="POST"' if status_url else ""
    return ('<Response><Stream bidirectional="true" keepCallAlive="true" '
            f'contentType="audio/x-mulaw;rate=8000"{extra}>{escape(stream_url)}</Stream></Response>')


def e164(number: str) -> str:
    n = str(number or "").strip()
    return n if n.startswith("+") else f"+{n}"


class PlivoVoiceProvider(VoiceProvider):
    name = "plivo"

    def __init__(self, auth_id: str, auth_token: str, timeout: float = 15.0):
        if not (auth_id and auth_token):
            raise ValueError("Plivo auth ID and auth token are required")
        self._auth = (auth_id, auth_token)
        self._base = f"{API}/{auth_id}/"
        self._timeout = timeout

    def _req(self, method: str, path: str, **kw) -> dict:
        try:
            r = httpx.request(method, f"{self._base}{path}", auth=self._auth, timeout=self._timeout, **kw)
        except httpx.HTTPError as exc:
            raise TransientVoiceError(f"plivo network error: {type(exc).__name__}") from exc
        if r.status_code == 429 or r.status_code >= 500:
            raise TransientVoiceError(f"plivo status {r.status_code}")
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code in (401, 403):
            raise ProviderAuthError("Plivo didn't accept the auth ID and auth token")
        if r.status_code >= 400:
            raise ValueError(str((body or {}).get("error") or f"Plivo returned {r.status_code}")[:300])
        return body if isinstance(body, dict) else {}

    def verify(self) -> str:
        body = self._req("GET", "")
        return str(body.get("name") or body.get("account_type") or "Plivo account")[:80]

    def call_live(self, call_uuid: str) -> bool:
        """True when this account has this call in progress (inbound calls aren't signed: ask Plivo)."""
        try:
            self._req("GET", f"Call/{call_uuid}/", params={"status": "live"})
        except ValueError:
            return False  # 404: not a live call of this account
        return True

    def list_numbers(self) -> list[dict]:
        out, offset = [], 0
        for _ in range(20):  # up to 1,000 numbers
            body = self._req("GET", f"Number/?limit=50&offset={offset}")
            rows = body.get("objects") or []
            for n in rows:
                if n.get("number"):
                    out.append({"number": e164(n["number"]), "ref": str(n["number"]),
                                "label": str(n.get("alias") or "")[:80] or None})
            if not (body.get("meta") or {}).get("next") or not rows:
                break
            offset += len(rows)
        return out

    def ensure_application(self, app_id: str | None, name: str, answer_url: str, hangup_url: str) -> str:
        """Create (or update) the Plivo application that answers inbound calls; returns its id."""
        data = {"answer_url": answer_url, "answer_method": "POST", "hangup_url": hangup_url, "hangup_method": "POST"}
        if app_id:
            try:
                self._req("POST", f"Application/{app_id}/", json=data)
                return app_id
            except ValueError:
                pass  # deleted in Plivo's console: make a new one
        body = self._req("POST", "Application/", json={"app_name": name[:60], **data})
        return str(body.get("app_id") or "")

    def configure_inbound(self, number_ref: str, app_id: str) -> None:
        self._req("POST", f"Number/{number_ref.lstrip('+')}/", json={"app_id": app_id})

    def place(self, call: OutboundCall) -> CallResult:
        answer = call.meta.get("answer_url")
        if not answer:
            return CallResult(accepted=False, provider=self.name, error_code="NO_STREAM",
                              error_message="No answer URL for the call")
        data = {"from": call.caller_id.lstrip("+"), "to": call.to.lstrip("+"), "answer_url": answer,
                "answer_method": "POST", "ring_timeout": 30,
                "time_limit": int(call.meta.get("time_limit_secs") or 600)}
        if call.status_callback:
            data.update({"hangup_url": call.status_callback, "hangup_method": "POST",
                         "ring_url": call.status_callback, "ring_method": "POST"})
        try:
            body = self._req("POST", "Call/", json=data)
        except ProviderAuthError as exc:
            return CallResult(accepted=False, provider=self.name, error_code="AUTH", error_message=str(exc))
        except ValueError as exc:
            return CallResult(accepted=False, provider=self.name, error_code="REJECTED", error_message=str(exc))
        ref = body.get("request_uuid")
        if isinstance(ref, list):
            ref = ref[0] if ref else None
        return CallResult(accepted=True, provider=self.name, provider_call_id=str(ref) if ref else None)


def parse_callback(p: dict) -> dict:
    """The fields we use from a Plivo ring, answer or hangup callback, normalised."""
    try:
        talk = int(p.get("Duration") or p.get("BillDuration") or 0)
    except (TypeError, ValueError):
        talk = 0
    event = str(p.get("Event") or "").lower()
    status = str(p.get("CallStatus") or "").lower()
    return {"sid": str(p.get("CallUUID") or "")[:64], "request": str(p.get("RequestUUID") or "")[:64],
            "status": status[:20], "event": event[:20], "talk_seconds": talk,
            "cause": str(p.get("HangupCause") or p.get("HangupCauseName") or "")[:60] or None,
            "from": e164(p.get("From") or "")[:20] if p.get("From") else "",
            "to": e164(p.get("To") or "")[:20] if p.get("To") else ""}
