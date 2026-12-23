"""The business's own Twilio and Plivo accounts, all offline: μ-law audio, each provider's stream messages, how calls
are dialled (the request we send), Twilio's request signatures, Plivo's answer URL, and status callbacks that record
the answer and the billed talk time at the AI-minute price."""
import asyncio
import base64

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.voice import VoiceCall, VoiceConnection
from app.providers.voice import codec
from app.providers.voice.base import CallScript, OutboundCall
from app.providers.voice.plivo import PlivoVoiceProvider
from app.providers.voice.twilio import TwilioVoiceProvider, signature, valid_signature
from app.services.voice import connections, exotel_stream, wire
from tests import test_voice_ai
from tests.test_voice_ai import _live_call
from tests.voice_helpers import answered_ago, connect_provider

app_in = test_voice_ai.app_in
_clean_call_log = test_voice_ai._clean_call_log


# ------------------------------------------------------------------ audio and stream messages


def test_mulaw_round_trip_is_close_to_the_original():
    import array

    samples = array.array("h", [0, 100, -100, 1000, -1000, 8000, -8000, 32000, -32000])
    ulaw = codec.pcm_to_ulaw(samples.tobytes())
    assert len(ulaw) == len(samples) and ulaw[0] == 0xFF  # silence is 0xFF in μ-law
    back = array.array("h")
    back.frombytes(codec.ulaw_to_pcm(ulaw))
    for a, b in zip(samples, back, strict=True):
        assert abs(a - b) <= max(16, abs(a) // 16), (a, b)


def test_each_provider_speaks_its_own_stream_format():
    pcm = b"\x00\x00" * 800  # 100 ms of silence
    tw, pl, ex = wire.for_provider("twilio"), wire.for_provider("plivo"), wire.for_provider("exotel")
    e = tw.parse({"event": "start", "streamSid": "MZ1", "start": {"streamSid": "MZ1", "callSid": "CA1"}})
    assert (e.kind, e.sid, e.call_sid) == ("start", "MZ1", "CA1")
    media = tw.media("MZ1", pcm)
    assert media["streamSid"] == "MZ1" and len(codec.ulaw_to_pcm(base64.b64decode(media["media"]["payload"]))) == \
        len(pcm)
    assert tw.parse({"event": "media", "media": {"track": "outbound", "payload": ""}}).kind == "other"
    assert tw.parse({"event": "mark", "mark": {"name": "m1"}}).name == "m1"
    assert tw.clear("MZ1") == {"event": "clear", "streamSid": "MZ1"} and tw.stop("MZ1") is None
    e = pl.parse({"event": "start", "start": {"streamId": "S1", "callId": "C1"}})
    assert (e.kind, e.sid, e.call_sid) == ("start", "S1", "C1")
    assert pl.parse({"event": "playedStream", "name": "m2"}).name == "m2"  # our checkpoint has played
    assert pl.media("S1", pcm)["event"] == "playAudio" and pl.mark("S1", "m3") == {
        "event": "checkpoint", "streamId": "S1", "name": "m3"}
    assert pl.clear("S1") == {"event": "clearAudio", "streamId": "S1"}
    assert ex.stop("X") == {"event": "stop", "stream_sid": "X"}


class _Socket:
    def __init__(self):
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []

    async def receive(self):
        return await self.inbox.get()

    async def send(self, msg):
        self.sent.append(msg)
        if msg.get("event") == "checkpoint":  # Plivo says the audio up to the checkpoint has played
            await self.inbox.put({"event": "playedStream", "name": msg["name"]})

    async def close(self):
        await self.inbox.put(None)


class _TTS:
    def __init__(self):
        self.spoken: list[str] = []

    async def synthesize(self, text, voice):
        self.spoken.append(text)
        yield b"\x10\x00" * 1700


def test_a_message_plays_over_a_plivo_stream(monkeypatch):
    """The same bridge runs a Plivo call: μ-law playAudio, checkpoints, and closing the socket to hang up."""
    monkeypatch.setattr(exotel_stream, "mark_answered", lambda call_id, sid, provider: True)
    info = {"ai": False, "language": "en-IN", "voice": "v", "attempt": 1, "opt_out": False,
            "steps": [{"kind": "say", "text": "Your order has shipped.", "url": None, "voice": "v"}], "prompt": None}

    async def go():
        sock, tts = _Socket(), _TTS()
        b = exotel_stream.ExotelBridge("call-p", sock.receive, sock.send, tts=tts, loader=lambda cid: info,
                                       close=sock.close, wire=wire.for_provider("plivo"))
        await sock.inbox.put({"event": "start", "start": {"streamId": "S9", "callId": "C9"}})
        await asyncio.wait_for(b.run(), 20)
        return sock, tts

    sock, tts = asyncio.run(go())
    events = [m["event"] for m in sock.sent]
    assert tts.spoken == ["Your order has shipped."]
    assert "playAudio" in events and "checkpoint" in events and "stop" not in events
    play = next(m for m in sock.sent if m["event"] == "playAudio")
    assert play["media"]["contentType"] == "audio/x-mulaw" and play["media"]["sampleRate"] == 8000


# ------------------------------------------------------------------ dialling


def test_twilio_and_plivo_dial_with_a_stream(monkeypatch):
    sent = []

    def fake_request(method, url, **kw):
        sent.append((method, url, kw))
        body = {"sid": "CA9"} if "twilio" in url else {"request_uuid": "RQ9", "message": "call fired"}
        return httpx.Response(201, json=body)

    monkeypatch.setattr(httpx, "request", fake_request)
    call = OutboundCall(to="+919876543210", caller_id="+918047112233", script=CallScript(steps=()),
                        status_callback="https://api.example.com/status/c1/1",
                        meta={"stream_url": "wss://api.example.com/stream/x/ws",
                              "answer_url": "https://api.example.com/answer/c1/1", "time_limit_secs": 360})
    res = TwilioVoiceProvider("AC1", "tok").place(call)
    assert res.accepted and res.provider_call_id == "CA9"
    method, url, kw = sent[-1]
    data = dict(kw["data"])
    assert url.endswith("/Accounts/AC1/Calls.json") and data["To"] == "+919876543210"
    assert data["Twiml"] == '<Response><Connect><Stream url="wss://api.example.com/stream/x/ws"/></Connect></Response>'
    assert [v for k, v in kw["data"] if k == "StatusCallbackEvent"] == ["initiated", "ringing", "answered",
                                                                         "completed"]
    assert data["TimeLimit"] == "360" and kw["auth"] == ("AC1", "tok")
    res = PlivoVoiceProvider("MA1", "tok").place(call)
    assert res.accepted and res.provider_call_id == "RQ9"
    method, url, kw = sent[-1]
    assert url.endswith("/Account/MA1/Call/") and kw["json"]["from"] == "918047112233"
    assert kw["json"]["to"] == "919876543210" and kw["json"]["answer_url"] == "https://api.example.com/answer/c1/1"
    assert kw["json"]["hangup_url"] == "https://api.example.com/status/c1/1" and kw["json"]["time_limit"] == 360
    # A rejected number is reported, not retried; a 5xx is retried later.
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(400, json={"message": "Invalid To"}))
    res = TwilioVoiceProvider("AC1", "tok").place(call)
    assert not res.accepted and "Invalid To" in res.error_message


def test_twilio_signatures():
    params = {"CallSid": "CA1", "CallStatus": "completed", "CallDuration": "42"}
    sig = signature("secret", "https://api.example.com/x", params)
    assert valid_signature("secret", "https://api.example.com/x", params, sig)
    assert not valid_signature("other", "https://api.example.com/x", params, sig)
    assert not valid_signature("secret", "https://api.example.com/y", params, sig)
    assert not valid_signature("secret", "https://api.example.com/x", params, "")


# ------------------------------------------------------------------ callbacks


def _as(a, provider: str, number: str, kind: str) -> tuple[str, dict]:
    """A live-looking call on this provider (the campaign ran in simulation first)."""
    conn = connect_provider(a, provider, [(number, kind)])
    call_id, _ = _live_call(a)
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        call.provider, call.status, call.answered_at, call.ended_at, call.provider_call_id = \
            provider, "dialing", None, None, None
        db.commit()
        return call_id, {"conn": conn, "attempt": call.attempts}


def test_plivo_answer_url_streams_the_call_and_hangup_bills_the_talk_time(app_in):
    a = app_in
    call_id, x = _as(a, "plivo", "+918047112244", "series_140")
    with SessionLocal() as db:
        conn = db.get(VoiceConnection, x["conn"]["id"])
        answer = connections.answer_url(conn, call_id, x["attempt"]).split("/api/v1", 1)[1]
        status = connections.status_url(conn, call_id, x["attempt"]).split("/api/v1", 1)[1]
    r = a.client.post(f"/api/v1{answer}", data={"CallUUID": "uuid-1", "CallStatus": "in-progress"})
    assert r.status_code == 200 and f"/public/voice/stream/plivo/{call_id}/" in r.text
    assert 'bidirectional="true"' in r.text and "audio/x-mulaw" in r.text
    # A wrong attempt is hung up; an unknown connection is refused.
    stale = answer.rsplit("/", 1)[0] + f"/{x['attempt'] + 7}"
    assert "<Hangup/>" in a.client.post(f"/api/v1{stale}", data={}).text
    assert a.client.post(f"/api/v1/public/voice/plivo/{'z' * 40}/answer/{call_id}/1").status_code == 401
    a.client.post(f"/api/v1{status}", data={"CallUUID": "uuid-1", "CallStatus": "ringing"})
    a.client.post(f"/api/v1{status}", data={"CallUUID": "uuid-1", "CallStatus": "in-progress"})
    answered_ago(call_id, 80)
    done = {"CallUUID": "uuid-1", "CallStatus": "completed", "Duration": "75", "BillDuration": "120"}
    assert a.client.post(f"/api/v1{status}", data=done).status_code == 204
    a.client.post(f"/api/v1{status}", data=done)  # a retried callback changes nothing
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        assert call.provider_call_id == "uuid-1" and call.status == "completed" and call.duration_seconds == 75
        assert call.billable_minutes == 2 and float(call.cost) == pytest.approx(2 * 4.99)
    # The stream measured longer than the callback said: the longer time is billed.
    exotel_stream.stream_ended(call_id, 200)
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        assert call.duration_seconds == 200 and call.billable_minutes == 4


def test_reported_talk_time_is_held_to_what_could_have_happened():
    from datetime import timedelta

    from app.services.voice import events
    from app.utils.time import utcnow

    now = utcnow()
    call = VoiceCall(answered_at=now - timedelta(seconds=90))
    assert events._plausible_talk_time(call, 10_000_000, now) == 150  # 90 s since the answer, plus a minute
    assert events._plausible_talk_time(VoiceCall(), 10_000_000, now) == events.MAX_TALK_SECONDS
    assert events._plausible_talk_time(call, -5, now) == 0


def test_twilio_status_callbacks_must_be_signed(app_in):
    a = app_in
    call_id, x = _as(a, "twilio", "+918047112255", "series_140")
    with SessionLocal() as db:
        conn = db.get(VoiceConnection, x["conn"]["id"])
        url = connections.status_url(conn, call_id, x["attempt"])
        token = connections.creds(conn)["auth_token"]
    path = "/api/v1" + url.split("/api/v1", 1)[1]
    busy = {"CallSid": "CA7", "CallStatus": "busy"}
    assert a.client.post(path, data=busy, headers={"x-twilio-signature": "forged"}).status_code == 401
    with SessionLocal() as db:
        assert db.get(VoiceCall, call_id).status == "dialing"
    for params in ({"CallSid": "CA7", "CallStatus": "ringing"}, {"CallSid": "CA7", "CallStatus": "in-progress"},
                   {"CallSid": "CA7", "CallStatus": "completed", "CallDuration": "30"}):
        r = a.client.post(path, data=params, headers={"x-twilio-signature": signature(token, url, params)})
        assert r.status_code == 204
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        assert call.status == "completed" and call.duration_seconds == 30 and call.billable_minutes == 1
        assert call.provider_call_id == "CA7"


def test_live_campaign_dials_through_your_account(app_in, monkeypatch):
    """A live campaign call: placed with the number's own account, with the call's stream and status URLs."""
    a = app_in
    connect_provider(a, "twilio", [("+918047112266", "series_140")])
    x = test_voice_ai.ai_campaign(a)
    placed = []

    def fake_request(method, url, **kw):
        placed.append(dict(kw.get("data") or []))
        return httpx.Response(201, json={"sid": f"CA-{len(placed)}"})

    monkeypatch.setattr(settings, "VOICE_MODE", "live")
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "speech-key")
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "never-called")  # nothing is said until a call streams
    monkeypatch.setattr(httpx, "request", fake_request)
    r = a.post(f"{a.v}/campaigns/{x['campaign']['id']}/send")
    assert r.status_code == 200, r.text
    assert placed and all(p["From"] == "+918047112266" for p in placed)
    assert "/public/voice/stream/twilio/" in placed[0]["Twiml"] and "/webhooks/voice/twilio/" in \
        placed[0]["StatusCallback"]
    with SessionLocal() as db:
        calls = list(db.scalars(select(VoiceCall).where(VoiceCall.campaign_id == x["campaign"]["id"],
                                                        VoiceCall.provider == "twilio")))
        assert calls and all(c.provider_call_id.startswith("CA-") for c in calls)


# ------------------------------------------------------------------ Sarvam speech (faked socket: no network)


class _FakeSarvam:
    """A Sarvam WebSocket: records what we send, replays the messages it was given."""

    def __init__(self, replies: list):
        self.sent: list = []
        self.replies = replies
        self.url = self.headers = None

    async def send(self, data):
        self.sent.append(data)

    async def close(self):
        self.sent.append("<closed>")

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for r in self.replies:
            yield r

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def test_sarvam_speech_to_text_and_voices(monkeypatch):
    import json

    import websockets.asyncio.client as wsc

    from app.services.voice import speech

    monkeypatch.setattr(settings, "SARVAM_API_KEY", "sk_test_key")
    sock = _FakeSarvam([json.dumps({"event": "session.begin"}),
                        json.dumps({"event": "transcript.partial", "text": "नमस्ते मुझे"}),
                        json.dumps({"event": "transcript.final", "text": " नमस्ते, मुझे सोलर चाहिए "}),
                        json.dumps({"event": "error", "code": "chunk_too_large", "message": "x", "is_fatal": False}),
                        json.dumps({"event": "session.end"}),
                        json.dumps({"event": "transcript.final", "text": "never read"})])

    async def fake_connect(url, additional_headers=None, **kw):
        sock.url, sock.headers = url, additional_headers
        return sock

    monkeypatch.setattr(wsc, "connect", fake_connect)

    async def run():
        stt = speech.SpeechToText("hi-IN")
        await stt.connect()
        await stt.send(b"\x00" * 1000)  # buffered: under 100 ms
        await stt.send(b"\x01" * 1000)  # now one 1,600-byte frame goes out
        got = [r async for r in stt.results()]
        await stt.close()
        return got

    got = asyncio.run(run())
    assert sock.headers == {"api-subscription-key": "sk_test_key"}
    assert "language_code=hi-IN" in sock.url and "sample_rate=8000" in sock.url and "encoding=linear16" in sock.url
    assert sock.sent[0] == b"\x00" * 1000 + b"\x01" * 600 and sock.sent[1] == b"\x01" * 400  # rest flushed on close
    assert json.loads(sock.sent[2]) == {"event": "end"}
    assert got == [{"text": "नमस्ते मुझे", "final": False, "utterance_end": False},
                   {"text": "नमस्ते, मुझे सोलर चाहिए", "final": True, "utterance_end": True}]


def test_sarvam_text_to_speech_returns_8khz_pcm(monkeypatch):
    import json

    import websockets.asyncio.client as wsc

    from app.services.voice import speech

    pcm = b"\x10\x00" * 400
    wav = b"RIFF" + b"\x00" * 32 + b"data" + b"\x00" * 4 + pcm
    sock = _FakeSarvam([json.dumps({"type": "audio", "data": {"audio": base64.b64encode(wav).decode()}}),
                        json.dumps({"type": "audio", "data": {"audio": base64.b64encode(pcm).decode()}}),
                        json.dumps({"type": "event", "data": {"event_type": "final"}}),
                        json.dumps({"type": "audio", "data": {"audio": base64.b64encode(b"late").decode()}})])

    def fake_connect(url, additional_headers=None, **kw):
        sock.url = url
        return sock

    monkeypatch.setattr(wsc, "connect", fake_connect)

    async def run():
        return [c async for c in speech.TextToSpeech().synthesize("नमस्ते!", speech.voice_for("hi-IN", "male"))]

    chunks = asyncio.run(run())
    assert chunks == [pcm, pcm]  # the WAV header is dropped; nothing after "final"
    config, text, flush = (json.loads(m) for m in sock.sent)
    assert config == {"type": "config", "data": {"language_code": "hi-IN", "speaker": "shubh", "speech_sample_rate": 8000,
                                                 "output_audio_codec": "linear16", "enable_preprocessing": True,
                                                 "min_buffer_size": 30}}
    assert text == {"type": "text", "data": {"text": "नमस्ते!"}} and flush == {"type": "flush"}
    assert "model=bulbul" in sock.url and "send_completion_event=true" in sock.url
