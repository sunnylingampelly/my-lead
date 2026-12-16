"""Exotel voice adapter (India: 140-series and 160-series ExoPhones), Connect Voice AI API.

A call is dialled with POST /v1/Accounts/{sid}/Calls/connect.json and StreamUrl + StreamType=bidirectional: when
the person answers, Exotel opens our WebSocket (services/voice/exotel_stream.py) and streams the call audio both
ways (raw 16-bit PCM, 8 kHz, mono, base64 in JSON events). Lead Orbit speaks and listens itself: message calls
play their text and recording; AI agents run the same conversation as on Telnyx. Closing the stream ends the call.

Call progress (answered, the final status and talk time) arrives at /api/v1/webhooks/voice/exotel/{secret}.
Exotel does not sign callbacks, so the URL carries EXOTEL_WEBHOOK_SECRET; CustomField carries "{call id}:{attempt}".

Docs: https://developer.exotel.com/docs/agentstream/connect-voice-ai and
https://developer.exotel.com/docs/voice-v1/api-reference/status-callback
"""
import httpx

from app.providers.voice.base import CallResult, OutboundCall, TransientVoiceError, VoiceProvider

SAMPLE_RATE = 8000  # the phone call itself is 8 kHz, so a higher stream rate adds nothing


class ExotelVoiceProvider(VoiceProvider):
    name = "exotel"

    def __init__(self, api_key: str, api_token: str, account_sid: str, subdomain: str = "api.in.exotel.com",
                 timeout: float = 15.0):
        if not (api_key and api_token and account_sid):
            raise ValueError("Exotel API key, API token and account SID are required")
        self._auth = (api_key, api_token)
        self._base = f"https://{subdomain.strip().removeprefix('https://').rstrip('/')}/v1/Accounts/{account_sid}"
        self._timeout = timeout

    def place(self, call: OutboundCall) -> CallResult:
        stream = call.meta.get("stream_url")
        if not stream:
            return CallResult(accepted=False, provider=self.name, error_code="NO_STREAM",
                              error_message="No stream URL for the call")
        state = call.meta.get("state") or {}
        data: list[tuple[str, str]] = [
            ("From", call.to), ("CallerId", call.caller_id), ("StreamUrl", stream),
            ("StreamType", "bidirectional"), ("CallType", "trans"),
            ("TimeLimit", str(int(call.meta.get("time_limit_secs") or 600))), ("TimeOut", "30"),
            ("CustomField", f"{state.get('c', '')}:{state.get('a', '')}"[:128]),
        ]
        if call.status_callback:
            data += [("StatusCallback", call.status_callback), ("StatusCallbackContentType", "application/json"),
                     ("StatusCallbackEvents[0]", "answered"), ("StatusCallbackEvents[1]", "terminal")]
        try:
            r = httpx.post(f"{self._base}/Calls/connect.json", data=data, auth=self._auth, timeout=self._timeout)
        except httpx.HTTPError as exc:
            raise TransientVoiceError(f"exotel network error: {type(exc).__name__}") from exc
        if r.status_code == 429 or r.status_code >= 500:
            raise TransientVoiceError(f"exotel status {r.status_code}")
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code >= 400 or not isinstance(body, dict):
            err = (body.get("RestException") if isinstance(body, dict) else None) or {}
            return CallResult(accepted=False, provider=self.name, error_code=str(err.get("Status") or r.status_code),
                              error_message=str(err.get("Message") or "Rejected by Exotel")[:500])
        return CallResult(accepted=True, provider=self.name, provider_call_id=(body.get("Call") or {}).get("Sid"))


def parse_callback(p: dict) -> dict:
    """The fields we use from an Exotel status callback (JSON or form), normalised."""
    legs = p.get("Legs") if isinstance(p.get("Legs"), list) else []
    on_call = 0
    for leg in legs:
        try:
            on_call = max(on_call, int((leg or {}).get("OnCallDuration") or 0))
        except (TypeError, ValueError):
            pass
    try:
        talk = int(p.get("ConversationDuration") or 0)
    except (TypeError, ValueError):
        talk = 0
    ref, _, attempt = str(p.get("CustomField") or "").partition(":")
    return {"sid": str(p.get("CallSid") or "")[:64], "status": str(p.get("Status") or "").lower()[:20],
            "event": str(p.get("EventType") or "").lower()[:20], "call_ref": ref[:36] or None,
            "attempt": int(attempt) if attempt.isdigit() else None, "talk_seconds": talk or on_call,
            "start_time": p.get("StartTime"), "end_time": p.get("EndTime") or p.get("DateUpdated")}
