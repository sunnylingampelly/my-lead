"""Telnyx voice adapter: Call Control (Voice API v2). Telnyx is the platform's only voice provider.

A call is dialed with POST /v2/calls on the Call Control application (TELNYX_CONNECTION_ID). Everything that
happens on the call (answered, answering-machine result, a message finished, a key pressed, hang-up) arrives as a
webhook at /api/v1/webhooks/voice/telnyx, and our flow (services/voice/telnyx_flow.py) answers with the next
command (speak, play audio, gather a keypress, start Conversation Relay for an AI agent, transfer, hang up).

`client_state` (base64 JSON, echoed back on every webhook) ties events to our call, its attempt number and the
step of the script, so webhooks can be handled statelessly and duplicates or late events from an earlier attempt
are ignored. Webhooks are signed with Ed25519 over "{telnyx-timestamp}|{raw body}".

Docs: https://developers.telnyx.com/api-reference/call-commands/dial and the call-commands reference.
"""
import base64
import json
import time

import httpx

from app.providers.voice.base import CallResult, OutboundCall, TransientVoiceError, VoiceProvider

API = "https://api.telnyx.com/v2"

# Text-to-speech voices by language and gender, as Telnyx voice ids (GET /v2/text-to-speech/voices). The voice
# must speak the call's language: Telnyx plays nothing when it doesn't (e.g. an English voice asked for Telugu).
# Azure neural voices cover the Indian languages; Amazon Polly neural voices the US ones.
VOICES = {
    ("en-IN", "female"): "Azure.en-IN-NeerjaNeural", ("en-IN", "male"): "Azure.en-IN-PrabhatNeural",
    ("hi-IN", "female"): "Azure.hi-IN-SwaraNeural", ("hi-IN", "male"): "Azure.hi-IN-MadhurNeural",
    ("ta-IN", "female"): "Azure.ta-IN-PallaviNeural", ("ta-IN", "male"): "Azure.ta-IN-ValluvarNeural",
    ("te-IN", "female"): "Azure.te-IN-ShrutiNeural", ("te-IN", "male"): "Azure.te-IN-MohanNeural",
    ("en-US", "female"): "AWS.Polly.Joanna-Neural", ("en-US", "male"): "AWS.Polly.Matthew-Neural",
    ("es-US", "female"): "AWS.Polly.Lupe-Neural", ("es-US", "male"): "AWS.Polly.Pedro-Neural",
    ("ar-AE", "female"): "AWS.Polly.Hala-Neural", ("ar-AE", "male"): "AWS.Polly.Zayd-Neural",
}


def voice_for(language: str | None, gender: str | None) -> str:
    lang, g = language or "en-US", gender if gender in ("female", "male") else "female"
    return VOICES.get((lang, g)) or VOICES.get((lang, "female")) or VOICES[("en-US", "female")]


def encode_state(data: dict) -> str:
    return base64.b64encode(json.dumps(data, separators=(",", ":")).encode()).decode()


def decode_state(value: str | None) -> dict:
    if not value:
        return {}
    try:
        data = json.loads(base64.b64decode(value))
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


class TelnyxVoiceProvider(VoiceProvider):
    name = "telnyx"

    def __init__(self, api_key: str, connection_id: str, webhook_url: str | None = None, timeout: float = 15.0):
        if not (api_key and connection_id):
            raise ValueError("Telnyx API key and Call Control application (connection) id are required")
        self._key, self._conn, self._hook, self._timeout = api_key, connection_id, webhook_url, timeout

    # -------------------------------------------------------------- HTTP

    def _post(self, path: str, body: dict) -> dict:
        try:
            r = httpx.post(f"{API}{path}", json=body, headers={"Authorization": f"Bearer {self._key}"},
                           timeout=self._timeout)
        except httpx.HTTPError as exc:
            raise TransientVoiceError(f"telnyx network error: {type(exc).__name__}") from exc
        if r.status_code == 429 or r.status_code >= 500:
            raise TransientVoiceError(f"telnyx status {r.status_code}")
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400:
            err = (data.get("errors") or [{}])[0]
            raise TelnyxRejected(str(err.get("code") or r.status_code),
                                 str(err.get("detail") or err.get("title") or "Rejected")[:500])
        return data.get("data") or {}

    # -------------------------------------------------------------- dial

    def place(self, call: OutboundCall) -> CallResult:
        ai = call.script.relay is not None
        body = {"connection_id": self._conn, "to": call.to, "from": call.caller_id, "timeout_secs": 30,
                "client_state": encode_state(call.meta.get("state") or {}),
                "time_limit_secs": int(call.meta.get("time_limit_secs") or (1800 if ai else 600))}
        if self._hook:
            body["webhook_url"], body["webhook_url_method"] = self._hook, "POST"
        if call.machine_detection:
            # AI calls hang up on voicemail; message calls wait for the beep and leave the message.
            body["answering_machine_detection"] = "detect" if ai else "detect_beep"
        if call.idempotency_key:
            body["command_id"] = call.idempotency_key
        try:
            data = self._post("/calls", body)
        except TelnyxRejected as exc:
            return CallResult(accepted=False, provider=self.name, error_code=exc.code, error_message=exc.message)
        return CallResult(accepted=True, provider=self.name, provider_call_id=data.get("call_control_id"))

    # -------------------------------------------------------------- commands on a live call

    def _action(self, ccid: str, action: str, body: dict) -> dict:
        return self._post(f"/calls/{ccid}/actions/{action}", body)

    def speak(self, ccid: str, text: str, voice: str, language: str | None, state: dict) -> None:
        body = {"payload": text[:3000], "voice": voice, "client_state": encode_state(state)}
        if language:
            body["language"] = language
        self._action(ccid, "speak", body)

    def play(self, ccid: str, audio_url: str, state: dict) -> None:
        self._action(ccid, "playback_start", {"audio_url": audio_url, "client_state": encode_state(state)})

    def gather(self, ccid: str, prompt: str, voice: str, language: str | None, state: dict) -> None:
        """Speak the opt-out prompt and wait up to 5 s for one key."""
        body = {"payload": prompt[:3000], "voice": voice, "minimum_digits": 1, "maximum_digits": 1,
                "maximum_tries": 1, "timeout_millis": 5000, "valid_digits": "0123456789*#",
                "client_state": encode_state(state)}
        if language:
            body["language"] = language
        self._action(ccid, "gather_using_speak", body)

    def start_relay(self, ccid: str, url: str, greeting: str, voice: str, language: str, state: dict) -> None:
        """Telnyx Conversation Relay: Telnyx speaks, transcribes and talks to our WebSocket (barge-in on)."""
        self._action(ccid, "conversation_relay_start", {
            # The greeting always plays in full: people say "Hello?" as they pick up, which would otherwise cut it off.
            "url": url, "greeting": greeting, "voice": voice, "language": language, "interruptible": "any",
            "interruptible_greeting": "none",
            "dtmf_detection": True, "client_state": encode_state(state)})

    def answer(self, ccid: str, state: dict) -> None:
        """Pick up an incoming call; later webhooks of the call carry this client_state."""
        self._action(ccid, "answer", {"client_state": encode_state(state)})

    def transfer(self, ccid: str, to: str, from_: str, state: dict) -> None:
        self._action(ccid, "transfer", {"to": to, "from": from_, "client_state": encode_state(state)})

    def hangup(self, ccid: str, state: dict | None = None) -> None:
        self._action(ccid, "hangup", {"client_state": encode_state(state or {})})


class TelnyxRejected(Exception):
    """Telnyx refused a request (4xx other than 429). Not retryable as-is."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


def list_numbers(api_key: str, timeout: float = 15.0) -> list[dict]:
    """Phone numbers on the Telnyx account, to load into the caller pool."""
    r = httpx.get(f"{API}/phone_numbers", params={"page[size]": 100, "filter[status]": "active"},
                  headers={"Authorization": f"Bearer {api_key}"}, timeout=timeout)
    r.raise_for_status()
    return [{"number": n.get("phone_number"), "label": n.get("connection_name")} for n in r.json().get("data", [])]


def verify_signature(public_key_b64: str, signature_b64: str, timestamp: str, body: bytes,
                     tolerance: int = 300) -> bool:
    """Ed25519 check of "{timestamp}|{raw body}" with replay protection."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        if abs(time.time() - int(timestamp)) > tolerance:
            return False
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64))
        key.verify(base64.b64decode(signature_b64), timestamp.encode() + b"|" + body)
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False
