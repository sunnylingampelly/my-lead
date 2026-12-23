"""Twilio voice adapter (the business's own Twilio account and numbers).

An outbound call is POST /2010-04-01/Accounts/{sid}/Calls.json with inline TwiML <Connect><Stream>: when the person
answers, Twilio opens our WebSocket (services/voice/exotel_stream.py with the Twilio wire) and streams the call audio
both ways as base64 μ-law, 8 kHz. Closing the stream ends <Connect>, and with no TwiML after it the call ends.
Progress (ringing, answered, completed with CallDuration) is posted to the status callback, whose URL carries the
connection's token and the call; requests are also signed (X-Twilio-Signature, HMAC-SHA1 with the auth token).
Inbound: the number's VoiceUrl points at /public/voice/twilio/{token}/incoming, which answers with the same TwiML.

Docs: https://www.twilio.com/docs/voice/api/call-resource, https://www.twilio.com/docs/voice/media-streams and
https://www.twilio.com/docs/usage/security#validating-requests
"""
import base64
import hashlib
import hmac
from xml.sax.saxutils import quoteattr

import httpx

from app.providers.voice.base import CallResult, OutboundCall, TransientVoiceError, VoiceProvider

API = "https://api.twilio.com/2010-04-01"
STATUS_EVENTS = ("initiated", "ringing", "answered", "completed")


class ProviderAuthError(Exception):
    """The account rejected the credentials (or they lack permission)."""


def stream_twiml(stream_url: str) -> str:
    return f"<Response><Connect><Stream url={quoteattr(stream_url)}/></Connect></Response>"


def signature(auth_token: str, url: str, params: dict[str, str]) -> str:
    data = url + "".join(k + params[k] for k in sorted(params))
    return base64.b64encode(hmac.new(auth_token.encode(), data.encode(), hashlib.sha1).digest()).decode()


def valid_signature(auth_token: str, url: str, params: dict[str, str], given: str) -> bool:
    return bool(given) and hmac.compare_digest(signature(auth_token, url, params), given)


class TwilioVoiceProvider(VoiceProvider):
    name = "twilio"

    def __init__(self, account_sid: str, auth_token: str, timeout: float = 15.0):
        if not (account_sid and auth_token):
            raise ValueError("Twilio account SID and auth token are required")
        self._auth = (account_sid, auth_token)
        self._base = f"{API}/Accounts/{account_sid}"
        self._timeout = timeout

    def _req(self, method: str, path: str, **kw) -> dict:
        try:
            r = httpx.request(method, f"{self._base}{path}", auth=self._auth, timeout=self._timeout, **kw)
        except httpx.HTTPError as exc:
            raise TransientVoiceError(f"twilio network error: {type(exc).__name__}") from exc
        if r.status_code == 429 or r.status_code >= 500:
            raise TransientVoiceError(f"twilio status {r.status_code}")
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code in (401, 403):
            raise ProviderAuthError("Twilio didn't accept the account SID and auth token")
        if r.status_code >= 400:
            raise ValueError(str((body or {}).get("message") or f"Twilio returned {r.status_code}")[:300])
        return body if isinstance(body, dict) else {}

    def verify(self) -> str:
        """The account's name; raises ProviderAuthError when the credentials are wrong."""
        body = self._req("GET", ".json")
        if (body.get("status") or "active") != "active":
            raise ProviderAuthError(f"This Twilio account is {body.get('status')}")
        return str(body.get("friendly_name") or "Twilio account")[:80]

    def list_numbers(self) -> list[dict]:
        out, path = [], "/IncomingPhoneNumbers.json?PageSize=200"
        for _ in range(10):  # up to 2,000 numbers
            body = self._req("GET", path)
            for n in body.get("incoming_phone_numbers") or []:
                if n.get("phone_number"):
                    out.append({"number": str(n["phone_number"]), "ref": str(n.get("sid") or ""),
                                "label": str(n.get("friendly_name") or "")[:80] or None})
            nxt = body.get("next_page_uri")
            if not nxt:
                break
            path = str(nxt).split(f"/Accounts/{self._auth[0]}", 1)[-1]
        return out

    def configure_inbound(self, number_ref: str, voice_url: str, status_url: str) -> None:
        self._req("POST", f"/IncomingPhoneNumbers/{number_ref}.json",
                  data={"VoiceUrl": voice_url, "VoiceMethod": "POST", "StatusCallback": status_url,
                        "StatusCallbackMethod": "POST"})

    def place(self, call: OutboundCall) -> CallResult:
        stream = call.meta.get("stream_url")
        if not stream:
            return CallResult(accepted=False, provider=self.name, error_code="NO_STREAM",
                              error_message="No stream URL for the call")
        data: list[tuple[str, str]] = [
            ("To", call.to), ("From", call.caller_id), ("Twiml", stream_twiml(stream)), ("Timeout", "30"),
            ("TimeLimit", str(int(call.meta.get("time_limit_secs") or 600))),
        ]
        if call.status_callback:
            data += [("StatusCallback", call.status_callback), ("StatusCallbackMethod", "POST")]
            data += [("StatusCallbackEvent", e) for e in STATUS_EVENTS]
        try:
            body = self._req("POST", "/Calls.json", data=data)
        except ProviderAuthError as exc:
            return CallResult(accepted=False, provider=self.name, error_code="AUTH", error_message=str(exc))
        except ValueError as exc:
            return CallResult(accepted=False, provider=self.name, error_code="REJECTED", error_message=str(exc))
        return CallResult(accepted=True, provider=self.name, provider_call_id=body.get("sid"))


def parse_callback(p: dict) -> dict:
    """The fields we use from a Twilio status callback, normalised."""
    try:
        talk = int(p.get("CallDuration") or 0)
    except (TypeError, ValueError):
        talk = 0
    return {"sid": str(p.get("CallSid") or "")[:64], "status": str(p.get("CallStatus") or "").lower()[:20],
            "talk_seconds": talk, "error_code": str(p.get("ErrorCode") or "")[:20] or None,
            "from": str(p.get("From") or "")[:20], "to": str(p.get("To") or "")[:20]}
