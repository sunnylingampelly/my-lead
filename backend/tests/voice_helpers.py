"""Shared voice test helpers: connect a business's own phone provider account and numbers (as the business would,
through the API; simulation mode never calls the provider)."""


def answered_ago(call_id: str, seconds: int) -> None:
    """Pretend the call was answered this long ago (billed talk time can't exceed the time since the answer)."""
    from datetime import timedelta

    from app.core.database import SessionLocal
    from app.models.voice import VoiceCall
    from app.utils.time import utcnow

    with SessionLocal() as db:
        db.get(VoiceCall, call_id).answered_at = utcnow() - timedelta(seconds=seconds)
        db.commit()


def connect_provider(api, provider: str = "exotel", numbers: list[tuple[str, str]] = (), **creds) -> dict:
    """Connect a provider account to api.v's workspace and add numbers [(number, kind)]. Returns the connection."""
    fields = {"exotel": {"account_sid": "acme1", "api_key": "key123", "api_token": "tok-secret"},
              "plivo": {"auth_id": "MAPLIVO123", "auth_token": "plivo-secret"},
              "twilio": {"account_sid": "AC123", "auth_token": "twilio-secret"}}[provider]
    r = api.post(f"{api.v}/connections", json={"provider": provider, "credentials": {**fields, **creds}})
    assert r.status_code == 201, r.text
    conn = r.json()
    for number, kind in numbers:
        n = api.post(f"{api.v}/connections/{conn['id']}/numbers", json={"number": number, "kind": kind})
        assert n.status_code == 201, n.text
    return api.get(f"{api.v}/connections").json()["items"][-1]


class FakeTelnyx:
    """Stands in for TelnyxVoiceProvider in the call flow: records every command instead of calling Telnyx."""

    def __init__(self):
        self.commands: list[tuple] = []

    def speak(self, ccid, text, voice, language, state):
        self.commands.append(("speak", text, state.get("s")))

    def play(self, ccid, audio_url, state):
        self.commands.append(("play", audio_url, state.get("s")))

    def gather(self, ccid, prompt, voice, language, state):
        self.commands.append(("gather", prompt, state.get("s")))

    def start_relay(self, ccid, url, greeting, voice, language, state):
        self.commands.append(("relay", url, greeting, language))

    def answer(self, ccid, state):
        self.commands.append(("answer", state.get("c")))

    def transfer(self, ccid, to, from_, state):
        self.commands.append(("transfer", to, from_))

    def hangup(self, ccid, state=None):
        self.commands.append(("hangup",))


class TelnyxHooks:
    """Signed Telnyx Call Control webhooks for one call (Ed25519 over "{timestamp}|{body}")."""

    def __init__(self, client, monkeypatch, call_id: str, attempt: int, ccid: str = "cc-test"):
        import base64

        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        from app.core.config import settings
        from app.services.voice import telnyx_flow

        self.client, self.call_id, self.attempt, self.ccid, self.n = client, call_id, attempt, ccid, 0
        self.priv = Ed25519PrivateKey.generate()
        pub = base64.b64encode(self.priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
        monkeypatch.setattr(settings, "TELNYX_PUBLIC_KEY", pub)
        self.api = FakeTelnyx()
        monkeypatch.setattr(telnyx_flow, "client", lambda: self.api)

    def post(self, event: str, step=None, attempt: int | None = None, sign: bool = True, **payload):
        import base64
        import json
        import time

        from app.providers.voice.telnyx import encode_state

        self.n += 1
        state = {"c": self.call_id, "a": self.attempt if attempt is None else attempt}
        if step is not None:
            state["s"] = step
        body = json.dumps({"data": {"id": f"evt-{self.call_id}-{self.n}", "event_type": event,
                                    "occurred_at": payload.pop("occurred_at", None),
                                    "payload": {"call_control_id": self.ccid, "client_state": encode_state(state),
                                                **payload}}}).encode()
        ts = str(int(time.time()))
        sig = base64.b64encode(self.priv.sign(ts.encode() + b"|" + body)).decode() if sign else "AAAA"
        return self.client.post("/api/v1/webhooks/voice/telnyx", content=body,
                                headers={"content-type": "application/json", "telnyx-signature-ed25519": sig,
                                         "telnyx-timestamp": ts})
